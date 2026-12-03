# Helpdesk com IA: da integração frágil à arquitetura resiliente

Entrega do desafio do módulo Arquitetura na Era da IA. O enunciado está no [repositório base](https://github.com/devfullcycle/desafio-arquitetura-era-ia-1).

## Visão geral

Recebi um helpdesk com quatro features de IA chamando os SDKs da OpenAI e da Anthropic direto do código, tudo síncrono, com o nome do modelo e as chaves dentro da aplicação. Reproduzi as dores, medi o acoplamento, e levei a aplicação para trás de um AI Gateway (LiteLLM Proxy). Hoje a aplicação pede uma capacidade por um nome lógico (`ticket-classification`, `reply-suggestion`, `topics-report`, `order-extraction`) usando uma chave virtual do gateway; o modelo físico, a credencial do provider, o preço, o timeout, o retry, o fallback, o orçamento e o limite de requisições ficam todos em `gateway/`. Trocar um modelo é editar um arquivo e reiniciar o gateway. Cada feature passou a ter o modo de execução que o contrato dela pede: classificação e extração síncronas com timeout explícito, sugestão de resposta em streaming, relatório de temas assíncrono com consulta de status.

Quando um provider cai, o gateway tenta o primário até 2 vezes e passa para o modelo `large` equivalente do outro provider, que dá a mesma saída. Para quem usa o helpdesk isso aparece como um ou dois segundos a mais, não como erro. Se os dois `large` estiverem fora, classificação, sugestão e relatório respondem com um modelo `mini`, que para essas três tarefas é aceitável; a extração de dados do pedido responde `503`, porque o `mini` confunde o número do pedido com o da nota fiscal e o resultado alimenta uma automação sem revisão humana. Com tudo fora, as features síncronas respondem `503` em segundos e o relatório vai para `failed` com o motivo. Em nenhum cenário a borda devolve `504`.

O código que chama o gateway fica em um único componente, `app/helpdesk/gateway.py`. Só o ponto de composição (`app/helpdesk/main.py`) o importa.

## Diagnóstico da v1

Tudo abaixo foi executado contra a tag `v1-coupled`, pela borda (`localhost:8000`), sem alterar `app/` (a exceção é a dor 4, desfeita antes da tag). Nos comandos, `$T` é o ticket de exemplo:

```
T='{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

### Dor 1: o relatório do mês nunca chega

```
curl -s -o /dev/null -w "%{http_code} em %{time_total}s\n" -X POST localhost:8000/reports/topics \
  -H "Content-Type: application/json" -d '{"start": "2026-08-01", "end": "2026-08-31"}'
curl -s "localhost:8090/admin/calls?last=500"     # repetido a cada 30 s
```

Observado: `504` em 30,03 s. No momento do `504` o `/admin/calls` tinha 5 chamadas `topics` em `claude-fake-large`. Continuei olhando: 8 chamadas aos 30 s depois, 11 com um minuto, e 26 chamadas (172.617 tokens de entrada) três minutos e meio depois do `504`, ainda subindo. O relatório de um dia só (137 tickets, um lote) leva 9,8 s; o mês são 34 lotes em sequência, perto de 5 minutos e meio. A borda desiste aos 30 s (`proxy_read_timeout 30s` em `edge/nginx.conf`), a aplicação não fica sabendo, e quem paga pelos tokens é a empresa, por um relatório que ninguém vai receber.

Causa: `app/helpdesk/report.py`, função `topics`, linhas 15 a 18. O laço chama `llm.call_anthropic` um lote depois do outro dentro da própria requisição HTTP. A rota em `main.py` é síncrona e não há nada que cancele o trabalho quando o cliente vai embora.

### Dor 2: o atendente espera 16 segundos olhando uma tela parada

```
curl -s -o /dev/null -w "primeiro byte em %{time_starttransfer}s, total %{time_total}s\n" \
  -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" -d "$T"
```

Observado: primeiro byte em 15,97 s, total 15,97 s. A resposta chega inteira de uma vez, e o `/admin/calls` registra a chamada `suggest` com `stream: false`. O modelo começa a gerar em 800 ms, mas ninguém vê nada até o fim: são 613 tokens a 40 tokens por segundo.

Causa: `app/helpdesk/llm.py`, função `call_anthropic` (linhas 20 a 26), que chama `messages.create` sem streaming, e `app/helpdesk/suggestion.py`, que devolve o texto completo num JSON.

### Dor 3: um provider fora ou travado para metade do helpdesk

Provider fora do ar:

```
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "anthropic", "mode": "error_500"}'
curl -s -w " [%{http_code} em %{time_total}s]\n" -X POST localhost:8000/tickets/reply-suggestion \
  -H "Content-Type: application/json" -d "$T"
curl -s -w " [%{http_code} em %{time_total}s]\n" -X POST localhost:8000/reports/topics \
  -H "Content-Type: application/json" -d '{"start": "2026-08-01", "end": "2026-08-01"}'
curl -s -w " [%{http_code} em %{time_total}s]\n" -X POST localhost:8000/tickets/classification \
  -H "Content-Type: application/json" -d "$T"
curl -s "localhost:8090/admin/calls?last=10"
```

Observado: F2 e F3 responderam `500 Internal Server Error` em 1,3 s cada. A F1 respondeu `200` normalmente. O `/admin/calls` mostra 3 chamadas `suggest` e 3 chamadas `topics` com status 500 (a original e os 2 retries padrão do SDK) e nenhuma tentativa em outro lugar.

Provider travado:

```
curl -s -X POST localhost:8090/admin/reset
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "openai", "mode": "timeout"}'
curl -s -o /dev/null -w "%{http_code} em %{time_total}s\n" -X POST localhost:8000/tickets/classification \
  -H "Content-Type: application/json" -d "$T"
curl -s -o /dev/null -w "%{http_code} em %{time_total}s\n" -X POST localhost:8000/tickets/extraction \
  -H "Content-Type: application/json" -d "$T"
```

Observado: F1 e F4 deram `504` da borda em 30,0 s cada. No `/admin/calls`, uma chamada para cada, ainda pendente (`duration_ms: null`). Conferi dentro do container: os dois SDKs vêm com `Timeout(connect=5.0, read=600, ...)` e `max_retries=2`. Sem a borda, cada requisição ficaria pendurada por até 30 minutos (3 tentativas de 600 s).

Causa: `app/helpdesk/llm.py`, linhas 8 e 9. Os dois clientes são criados sem `timeout` e sem `max_retries`, então valem os padrões dos SDKs. E cada feature importa direto `call_openai` ou `call_anthropic` (`classification.py`, `extraction.py`, `suggestion.py`, `report.py`), então não existe caminho alternativo quando o provider dela falha.

### Dor 4: trocar o modelo exige mudar código e reconstruir

```
sed -i 's/CLASSIFICATION_MODEL = "gpt-fake-large"/CLASSIFICATION_MODEL = "gpt-fake-mini"/' app/helpdesk/config.py
docker compose up -d --build --wait app
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-1", "text": "pedido atrasado"}'
curl -s "localhost:8090/admin/calls?last=1"
git checkout app/ && docker compose up -d --build --wait app      # desfeito
```

Observado: a troca só valeu depois de editar um arquivo de código e reconstruir a imagem, 14,8 s de rebuild e restart com a aplicação fora do ar. Depois disso o `/admin/calls` mostrou `"model": "gpt-fake-mini"`. Reiniciar o container sem rebuild não basta, porque o código é copiado para dentro da imagem.

Causa: `app/helpdesk/config.py`, linhas 10 a 13. Os quatro nomes de modelo físico são constantes no código. O mesmo arquivo lê as chaves dos providers (linhas 3 e 4), e por isso a aplicação recebe `FAKE_OPENAI_KEY` e `FAKE_ANTHROPIC_KEY` por `env_file`.

### Modelo `large` contra `mini`

Antes de decidir o fallback, chamei as quatro tarefas nos dois tamanhos, direto no provider:

| tarefa | `large` | `mini` |
|---|---|---|
| classify | 1,2 s | 0,4 s, mesma saída (comparei 25 tickets do arquivo: 0 diferentes) |
| extract | pedido `#605065`, produto `smartwatch` | pedido `#530720` (a nota fiscal), produto `null`. Em 60 tickets do arquivo, 15 saíram diferentes |
| suggest | 2.451 caracteres em 16,2 s | 1.091 caracteres em 2,1 s |
| topics (lote de 150 tickets) | 9,9 s | 2,7 s, mesma saída |

## Como rodar

Pré-requisitos: Docker com Compose v2, e Python 3.12 no host para os testes e a métrica. As portas 8000 (borda), 8090 (provider simulado) e 4000 (gateway) precisam estar livres.

Subida:

```
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health
```

Com as imagens já baixadas a subida leva uns 40 s, quase todos do gateway aplicando as migrações no banco. O `--wait` só retorna com as chaves virtuais já criadas.

Serviços do compose: `provider-fake`, `edge`, `app`, `gateway` (LiteLLM, configuração em `gateway/`) e `gateway-db` (Postgres do gateway, [ADR 0008](docs/adr/0008-postgres-para-o-estado-do-gateway.md)).

Testes (a instalação é uma vez só):

```
python3 -m venv .venv && .venv/bin/pip install -r tests/requirements.txt
```

```
.venv/bin/pytest tests/characterization -q
```

Esse é o comando da suíte de caracterização, e é o mesmo nas tags `v1-coupled` e `v2-decoupled` e na `main`. Ela chama a aplicação pela borda (`HELPDESK_URL`, padrão `http://localhost:8000`) e leva uns 40 s. Na `main`, os testes de `test_suggestion.py` e `test_report.py` foram atualizados para o contrato novo (streaming e assíncrono), comparando com os mesmos snapshots de conteúdo da v1.

Na `main` existe também `tests/flows/`, com os requisitos de experiência e os cenários de falha (provider em erro, travado, erro no meio do stream, sem modelo `large`):

```
.venv/bin/pytest tests -q                    # tudo, cerca de 3 minutos
.venv/bin/pytest tests -q -m "not slow"      # sem o relatório do mês inteiro
```

Métrica de acoplamento:

```
.venv/bin/pip install -r metrics/requirements.txt
.venv/bin/python metrics/coupling.py app/helpdesk main
```

O script recebe a pasta a medir e o nome do resultado, e grava `metrics/results/<nome>.csv` e `metrics/results/<nome>.png`. Para medir uma tag, rode o script da `main` sobre um checkout dela:

```
git worktree add ../v1 v1-coupled
.venv/bin/python metrics/coupling.py ../v1/app/helpdesk v1-coupled
git worktree remove ../v1
```

## Métrica

Os resultados estão em `metrics/results/`: [v1-coupled](metrics/results/v1-coupled.csv) ([gráfico](metrics/results/v1-coupled.png)), [v2-decoupled](metrics/results/v2-decoupled.csv) ([gráfico](metrics/results/v2-decoupled.png)) e [main](metrics/results/main.csv) ([gráfico](metrics/results/main.png)).

| componente | v1-coupled (I / A / D) | v2-decoupled (I / A / D) | main (I / A / D) |
|---|---|---|---|
| config | 0 / 0 / 1.00 (zona de dor) | removido | removido |
| llm | 0.20 / 0 / 0.80 (zona de dor) | removido | removido |
| schemas | 0 / 0 / 1.00 (zona de dor) | 0 / 0 / 1.00 (exceção) | 0 / 0 / 1.00 (exceção) |
| tickets | 0.50 / 0 / 0.50 | 0.50 / 0 / 0.50 | 0.50 / 0 / 0.50 |
| classification | 0.75 / 0 / 0.25 | 0.67 / 0 / 0.33 | 0.67 / 0 / 0.33 |
| extraction | 0.75 / 0 / 0.25 | 0.67 / 0 / 0.33 | 0.67 / 0 / 0.33 |
| suggestion | 0.75 / 0 / 0.25 | 0.67 / 0 / 0.33 | 0.67 / 0 / 0.33 |
| report | 0.80 / 0 / 0.20 | 0.67 / 0 / 0.33 | 0.67 / 0 / 0.33 |
| main | 1.00 / 0 / 0 | 1.00 / 0 / 0 | 1.00 / 0 / 0 |
| ports | | 0 / 1.00 / 0 | 0 / 0.60 / 0.40 |
| gateway | | 0.50 / 0 / 0.50 | 0.50 / 0 / 0.50 |
| jobs | | | 0.50 / 0 / 0.50 |

Leitura dos três gráficos:

**v1-coupled.** Três pontos no canto inferior esquerdo, a zona de dor: `config`, `llm` e `schemas`. Os dois primeiros são o problema de verdade. O `llm` conhece os dois SDKs e é importado pelas quatro features; o `config` guarda nome de modelo e credencial e é importado por seis módulos. É o desenho das dores 3 e 4 do diagnóstico.

**v2-decoupled.** `llm` e `config` somem do gráfico. No lugar do `llm` aparecem dois pontos: `ports` no canto superior esquerdo (abstrato e estável, em cima da Main Sequence) e `gateway` no meio da base (I = 0,5), importado só pelo `main`. As quatro features se juntam num ponto só (I = 0,67): todas passaram a importar exatamente `ports` e `schemas`. O `config` não foi para lugar nenhum do gráfico: o que ele guardava virou configuração do gateway ou valor entregue pelo `main` nos construtores.

**main.** Mesma forma da v2, com dois movimentos. Entra `jobs` (o repositório em memória dos relatórios assíncronos) no mesmo ponto de `gateway` e `tickets`. E `ports` desce de A = 1,00 para 0,60, porque ganhou duas classes concretas que fazem parte do contrato das portas: a exceção `ModelUnavailable` e o dataclass `ReportJob`. Continua fora da zona (D = 0,40).

Duas observações que não quero esconder. O D das features subiu de 0,25 para 0,33, mesmo elas dependendo de menos coisas e de uma abstração; nesse caso o número piora e o desenho melhora. E `gateway`, `tickets` e `jobs` estão exatamente na fronteira (I = 0,5), fora da zona pela definição. A discussão completa está no [ADR 0007](docs/adr/0007-leitura-da-metrica-de-acoplamento.md).

**Exceção declarada:** só `schemas`, os tipos de valor do contrato HTTP. É concreto e muito importado, mas só muda quando o contrato do helpdesk muda, e aí a mudança precisa mesmo chegar a todas as features. Justificativa no ADR 0007.

**Onde está a chamada ao gateway:** em `app/helpdesk/gateway.py`, e só nele. `grep -rnE "from \.(gateway|tickets|jobs) import" app/helpdesk/` mostra que só o `main.py` importa os adaptadores.

## Tabela de capacidades

| capacidade lógica | feature | modelo primário | fallback técnico | política com modelo fraco | tentativas por destino |
|---|---|---|---|---|---|
| `ticket-classification` | F1 classificar ticket | `gpt-fake-large` (openai) | `claude-fake-large` (anthropic) | aceita: `gpt-fake-mini` | 2 no primário, 2 no fallback técnico, 2 no modelo fraco |
| `reply-suggestion` | F2 sugerir resposta | `claude-fake-large` (anthropic) | `gpt-fake-large` (openai) | aceita: `gpt-fake-mini` | 2 no primário, 2 no fallback técnico, 2 no modelo fraco |
| `topics-report` | F3 relatório de temas | `claude-fake-large` (anthropic) | `gpt-fake-large` (openai) | aceita: `gpt-fake-mini` | 2 no primário, 2 no fallback técnico, 2 no modelo fraco |
| `order-extraction` | F4 extrair dados do pedido | `gpt-fake-large` (openai) | `claude-fake-large` (anthropic) | não aceita: falha com `503` | 2 no primário, 2 no fallback técnico |

O número máximo de tentativas por destino é 2 (a chamada e 1 retry com backoff), para todos os destinos. O retry mora só no gateway (`num_retries: 1` em `gateway/config.yaml`); o SDK da aplicação usa `max_retries=0`, para as tentativas não se multiplicarem. No pior caso uma requisição gera 6 chamadas ao provider (4 na F4).

Timeout por tentativa no gateway: 3 s em F1 e F4, 4 s até o primeiro trecho na F2, 15 s por lote na F3. Detalhes nos ADRs [0003](docs/adr/0003-capacidades-logicas-e-mapeamento.md), [0004](docs/adr/0004-modo-de-execucao-por-feature.md) e [0005](docs/adr/0005-politica-de-fallback.md).

## Tabela de fallback

O que acontece quando não há nenhum modelo `large` disponível (os dois em `error_500`):

| feature | resposta | status | o que aparece em `/admin/calls` |
|---|---|---|---|
| F1 classificar | classificação normal, feita pelo `gpt-fake-mini` | `200` | 2 falhas em cada `large`, depois 1 sucesso em `gpt-fake-mini` |
| F2 sugerir | stream normal até o `event: end`, com a sugestão mais curta do `gpt-fake-mini` | `200` | 2 falhas em cada `large`, depois 1 sucesso em `gpt-fake-mini` |
| F3 relatório | `202` no pedido; a tarefa chega a `done` e o relatório é feito pelo `gpt-fake-mini` | `202`, depois `303` e `200` | por lote: 2 falhas em cada `large`, depois 1 sucesso em `gpt-fake-mini` |
| F4 extrair | `{"detail": "O serviço de IA está indisponível no momento; tente novamente"}` | `503` | 2 falhas em cada `large` e nenhuma chamada a `mini` |

Para reproduzir:

```
curl -s -X POST localhost:8090/admin/reset
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "openai", "model": "gpt-fake-large", "mode": "error_500"}'
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "anthropic", "model": "claude-fake-large", "mode": "error_500"}'
```

Depois rode os `curl` da seção Fluxos e confira com `curl -s "localhost:8090/admin/calls?last=20"`. Para voltar ao normal: `curl -s -X POST localhost:8090/admin/reset`.

Com os dois providers inteiros fora (sem o campo `model`), não sobra nem o `mini`: F1 e F4 respondem `503`, a F2 responde `503` antes de abrir o stream, e a tarefa da F3 chega a `failed` com o motivo.

## Fluxos

Todos pela borda. Nos comandos, `$T` é o ticket de exemplo:

```
T='{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

### F1 Classificar ticket: síncrono

```
curl -s -w "\n[%{http_code} em %{time_total}s]\n" -X POST localhost:8000/tickets/classification \
  -H "Content-Type: application/json" -d "$T"
```

```
{"ticket_id":"TK-00042","category":"delivery","priority":"high"}
```

Leva cerca de 1,1 s. Com o provider primário travado responde pelo fallback em menos de 15 s. Sem nenhum destino, `503` com `detail`.

### F2 Sugerir resposta: streaming (SSE)

```
curl -sN -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" -d "$T"
```

```
data: {"chunk": "Olá!"}

data: {"chunk": " Sin"}

...

event: end
data: {"ticket_id": "TK-00042"}
```

`Content-Type: text/event-stream`. O primeiro trecho chega em menos de 1 s e o texto termina em uns 17 s. Se a geração quebrar no meio, o stream termina com:

```
event: error
data: {"ticket_id": "TK-00042", "message": "A geração foi interrompida"}
```

Para ver esse caso: `curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" -d '{"provider": "anthropic", "mode": "midstream_error"}'` e repita o `curl -sN`.

Para medir o tempo até o primeiro trecho: acrescente `-o /dev/null -w "primeiro byte em %{time_starttransfer}s, total %{time_total}s\n"`.

### F3 Relatório de temas: assíncrono

```
curl -si -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
  -d '{"start": "2026-08-01", "end": "2026-08-31"}'
```

```
HTTP/1.1 202 Accepted
Location: /reports/topics/status/3f9c2a7be1d4
Retry-After: 5

{"job_id":"3f9c2a7be1d4","state":"pending"}
```

Consulte a URL do `Location` (troque o id pelo que você recebeu):

```
curl -si localhost:8000/reports/topics/status/3f9c2a7be1d4
```

Enquanto roda, `200` com `{"state":"running","progress":"1800/5000"}`. Se falhar, `200` com `{"state":"failed","reason":"..."}`. Quando termina, `303 See Other` com `Location: /reports/topics/3f9c2a7be1d4`, e o relatório sai de:

```
curl -s localhost:8000/reports/topics/3f9c2a7be1d4
```

O mês inteiro leva cerca de um minuto e meio. Para fazer tudo de uma vez:

```
LOC=$(curl -si -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
  -d '{"start": "2026-08-01", "end": "2026-08-31"}' | grep -i "^location:" | tr -d '\r' | cut -d' ' -f2)
until [ "$(curl -s -o /dev/null -w '%{http_code}' localhost:8000$LOC)" = "303" ]; do curl -s localhost:8000$LOC; echo; sleep 5; done
curl -sL localhost:8000$LOC | head -c 300
```

Campos além do contrato sugerido: o corpo do `202` traz `job_id` e `state`, e o status pode devolver `{"state":"pending"}` (sem `progress`) no instante entre o pedido e o início do trabalho. Um id desconhecido responde `404`. O estado dos trabalhos fica em memória: reiniciar o serviço `app` apaga os relatórios.

### F4 Extrair dados do pedido: síncrono

```
curl -s -w "\n[%{http_code} em %{time_total}s]\n" -X POST localhost:8000/tickets/extraction \
  -H "Content-Type: application/json" -d "$T"
```

```
{"ticket_id":"TK-00042","order_number":"#481516","product":null}
```

Sem modelo `large` disponível, `503` com `detail` (não usa `mini`).

## Troca de modelo

Arquivo: `gateway/config.yaml`. Cada capacidade tem um bloco identificado por `model_name`. Para trocar o modelo físico, altere a linha `model` do bloco (e `api_base`, `api_key` e os preços, se mudar de provider ou de tamanho).

Exemplo: passar a classificação de `gpt-fake-large` para `gpt-fake-mini`. O bloco primário de `ticket-classification` é o primeiro do arquivo:

```yaml
  - model_name: ticket-classification
    litellm_params:
      model: openai/gpt-fake-mini            # era openai/gpt-fake-large
      api_base: http://provider-fake:8090/openai/v1
      api_key: os.environ/FAKE_OPENAI_KEY
      timeout: 3
      input_cost_per_token: 0.00000015       # era 0.0000025
      output_cost_per_token: 0.0000006       # era 0.00001
```

Depois reinicie só o gateway e espere ele ficar saudável (levou 13 s aqui):

```
docker compose restart gateway && docker compose up -d --wait gateway
```

Confira que a próxima chamada foi para o modelo novo e que a aplicação não reiniciou:

```
curl -s -X POST localhost:8090/admin/reset
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
curl -s "localhost:8090/admin/calls?last=1"
docker compose ps app
```

O `/admin/calls` mostra `"model":"gpt-fake-mini"`, e a coluna STATUS do `docker compose ps app` mostra que o container está no ar desde antes da troca. Para desfazer: `git checkout gateway/config.yaml` e o mesmo comando de restart.

Enquanto o gateway reinicia, as chamadas da aplicação respondem `503` na hora (medi uns 10 s de janela). Em produção o gateway teria mais de uma réplica para a troca não ter janela.

## Roteiro de governança

O gateway cria três chaves virtuais na subida, declaradas em `gateway/keys.json`: a da aplicação (`helpdesk-app`, US$ 100 a cada 30 dias e 600 requisições por minuto) e duas de demonstração com números pequenos, para dar para ver a recusa: `demo-orcamento` (orçamento de US$ 0,0003) e `demo-limite-rpm` (2 requisições por minuto). Os valores das chaves estão no `.env.example`. As requisições abaixo vão direto ao gateway (`localhost:4000`), que é quem recusa.

```
B='{"model": "ticket-classification", "messages": [{"role": "user", "content": "TASK: classify\nMeu pedido não chegou, urgente"}]}'
curl -s -X POST localhost:8090/admin/reset
```

Recusa por orçamento. Cada classificação custa US$ 0,00014; a recusa vem quando o gasto acumulado já passou do teto:

```
for i in 1 2 3 4 5; do
  curl -s -o /dev/null -w "$i -> %{http_code}\n" localhost:4000/v1/chat/completions \
    -H "Authorization: Bearer sk-demo-orcamento-0001" -H "Content-Type: application/json" -d "$B"
  sleep 1
done
curl -s "localhost:8090/admin/calls?last=50" | grep -o '"id"' | wc -l
```

Esperado: `200`, `200`, `200`, `429`, `429`, e 3 chamadas no provider. Para ver a mensagem (`Budget has been exceeded! ... Max budget: 0.0003`), repita um dos `curl` sem `-o /dev/null`.

Recusa por limite de requisições:

```
for i in 1 2 3 4; do
  curl -s -o /dev/null -w "$i -> %{http_code}\n" localhost:4000/v1/chat/completions \
    -H "Authorization: Bearer sk-demo-rpm-0001" -H "Content-Type: application/json" -d "$B"
done
curl -s "localhost:8090/admin/calls?last=50" | grep -o '"id"' | wc -l
```

Esperado: `200`, `200`, `429`, `429`, e 5 chamadas no provider no total (as 3 de antes e mais 2). As requisições recusadas não chegam ao provider. A mensagem é `Rate limit exceeded ... Limit type: requests`.

Para repetir o roteiro: o limite por minuto se renova sozinho depois de um minuto. O orçamento precisa ser zerado com a master key:

```
curl -s localhost:4000/key/update -H "Authorization: Bearer sk-gateway-master-0001" \
  -H "Content-Type: application/json" -d '{"key": "sk-demo-orcamento-0001", "spend": 0}' -o /dev/null -w "%{http_code}\n"
```

Para ver o gasto da chave da aplicação: `curl -s "localhost:4000/key/info?key=sk-helpdesk-app-0001" -H "Authorization: Bearer sk-gateway-master-0001"`.

## Mapa de decisões

| ADR | nível | resumo |
|---|---|---|
| [0001](docs/adr/0001-politica-de-providers-e-teto-de-gasto.md) Política de providers e teto de gasto | corporativa | A empresa aceita OpenAI e Anthropic, nenhuma capacidade depende de um provider só, e cada produto tem teto mensal (US$ 100 para o helpdesk). |
| [0002](docs/adr/0002-ai-gateway-litellm-entre-app-e-providers.md) AI Gateway entre a aplicação e os providers | solução | LiteLLM Proxy self-hosted como serviço `gateway`; a aplicação só fala com ele, com uma chave virtual. |
| [0003](docs/adr/0003-capacidades-logicas-e-mapeamento.md) Capacidades lógicas e mapeamento | solução | Um nome lógico por feature; modelo físico, provider e preço só em `gateway/config.yaml`. |
| [0004](docs/adr/0004-modo-de-execucao-por-feature.md) Modo de execução por feature | solução | F1 e F4 síncronas com timeout, F2 em streaming (SSE), F3 assíncrona com polling e worker dentro da aplicação. |
| [0005](docs/adr/0005-politica-de-fallback.md) Política de fallback | solução | Fallback para o `large` do outro provider em toda capacidade, 2 tentativas por destino; `mini` aceito em F1, F2 e F3, recusado na F4. |
| [0006](docs/adr/0006-governanca-de-chaves-orcamentos-e-limites.md) Governança de chaves, orçamentos e limites | solução | Uma chave virtual por consumidor, com orçamento, limite por minuto e lista de capacidades, aplicados no gateway. |
| [0007](docs/adr/0007-leitura-da-metrica-de-acoplamento.md) Leitura da métrica de acoplamento | software | Critério de pronto pela zona de dor; `schemas` é a única exceção, estável por natureza. |
| [0008](docs/adr/0008-postgres-para-o-estado-do-gateway.md) Postgres para o estado do gateway | solução | O serviço `gateway-db` existe porque chave virtual e orçamento do LiteLLM precisam de banco. |

O plano de refatoração, com o piloto, a revisão e o registro do handoff para o agente de IA, está em [docs/refactoring-plan.md](docs/refactoring-plan.md).

## Estrutura

```
app/helpdesk/
  main.py             ponto de composição: lê o ambiente, monta tudo, declara as rotas
  ports.py            portas (LanguageModel, TicketSource, ReportJobs) e os tipos do contrato delas
  gateway.py          único componente que chama o gateway (SDK openai apontado para ele)
  tickets.py          leitura de data/tickets.jsonl
  jobs.py             trabalhos de relatório em memória
  classification.py, extraction.py, suggestion.py, report.py    uma feature cada
  schemas.py          tipos de entrada e saída das rotas
gateway/
  config.yaml         capacidades, modelos, preços, timeouts, retry e fallback
  keys.json           chaves virtuais, orçamentos e limites
  entrypoint.sh, bootstrap_keys.py    sobem o LiteLLM e criam as chaves
tests/characterization/   suíte de caracterização
tests/flows/              requisitos de experiência e cenários de falha (só na main)
metrics/coupling.py       script da métrica; resultados em metrics/results/
docs/adr/                 decisões
docs/refactoring-plan.md  plano, piloto, revisão e handoff
```
