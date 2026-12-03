# 0004. Modo de execução de cada feature: F1 e F4 síncronas, F2 em streaming, F3 assíncrona

- Status: aceita
- Data: 2026-12-02
- Nível: solução

## Contexto

Na aplicação recebida as quatro features respondem de forma síncrona, com o resultado inteiro no corpo. A borda (`edge/nginx.conf`) encerra com `504` qualquer requisição que passe 30 s sem enviar um byte, e os SDKs vinham com timeout de 600 s e 2 retries. O que medi na v1, pela borda:

| feature | tempo | observação |
|---|---|---|
| F1 classificar | 1,1 s | |
| F4 extrair | 1,1 s | |
| F2 sugerir | 16,0 s até o primeiro byte, 16,0 s no total | o atendente olha uma tela parada |
| F3 relatório de um dia (137 tickets, 1 lote) | 9,8 s | |
| F3 relatório do mês (5.000 tickets, 34 lotes) | `504` aos 30,0 s | a aplicação continuou chamando o provider depois do `504` |

Para cada feature usei as três perguntas da árvore de decisão, nesta ordem: alguém está esperando agora? Cabe no orçamento de latência? É consumível aos poucos?

## Opções consideradas

Para cada feature: síncrono, streaming (SSE) ou Asynchronous Request-Reply (`202` e consulta de status).

Para a F3 assíncrona, onde roda o trabalho: (a) numa thread da própria aplicação, com o estado em memória; (b) numa fila com worker separado (Redis ou RabbitMQ e mais um serviço).

Para avisar que a F3 terminou: polling do status, webhook, ou manter uma conexão aberta (SSE ou WebSocket).

## Decisão

### F1 Classificar ticket: síncrono

- **Alguém está esperando agora?** Sim. O contrato diz que roda na abertura do ticket, com o cliente esperando a confirmação na tela.
- **Cabe no orçamento de latência?** Sim. São 1,1 s contra um limite de 3 s.
- **É consumível aos poucos?** Não. A saída é curta e de valores fixos (`category` e `priority`). Meio JSON não serve para nada.

Com alguém esperando, resposta rápida e nada para mostrar pela metade, o síncrono é o modo mais simples que atende. O que mudou em relação à v1 foi o timeout explícito: 3 s por tentativa no gateway e 12 s no cliente da aplicação. Com o primário travado (`timeout`), a F1 respondeu `200` pelo outro provider em 9,3 s. Sem nenhum destino, responde `503` com `detail`.

### F2 Sugerir resposta: streaming (SSE)

- **Alguém está esperando agora?** Sim. O atendente está olhando a tela.
- **Cabe no orçamento de latência?** Não. A resposta completa leva 16 s e o limite de experiência é 1,5 s para o primeiro trecho. Nenhuma troca de modelo `large` resolve isso: são 600 tokens a 40 tokens por segundo.
- **É consumível aos poucos?** Sim. O contrato diz que o atendente "começa a ler e editar assim que o texto aparece", e a saída é texto longo.

Streaming muda a espera percebida sem mudar o tempo total: o primeiro trecho chegou em 0,87 s e o texto terminou em 16,7 s. Assíncrono seria errado aqui, porque o atendente está esperando e teria de ficar consultando um status para ler um texto que podia estar vendo ser escrito.

Contrato: `POST /tickets/reply-suggestion` responde `200` com `Content-Type: text/event-stream`. Cada trecho é um evento `data: {"chunk": "..."}`, e o fim é `event: end` com `{"ticket_id": ...}`.

Três detalhes que precisei resolver:

1. **A borda acumularia a resposta.** O nginx faz buffer de proxy por padrão e o `edge/nginx.conf` não desliga isso, e eu não posso alterar `edge/`. A aplicação envia o header `X-Accel-Buffering: no`, que o nginx respeita por resposta.
2. **Erro no meio.** Depois do primeiro trecho o status `200` já foi enviado. Se a geração quebra, o cliente recebe `event: error` com `{"ticket_id": ..., "message": "A geração foi interrompida"}` e o stream termina. Não tento recomeçar em outro modelo, porque o atendente veria o começo do texto duas vezes.
3. **Erro antes do primeiro trecho.** A aplicação puxa o primeiro trecho antes de abrir a resposta. Se nenhum destino responde, o cliente recebe um `503` comum em vez de um `200` seguido de erro. Com o primário travado, o primeiro trecho chegou em 11 s pelo outro provider (duas tentativas de 4 s no primário), abaixo dos 30 s de silêncio que a borda tolera.

O custo: a conexão fica aberta os 16 s, ocupando uma thread da aplicação e uma conexão na borda por atendente. Para o volume do helpdesk isso não é problema; para dez vezes esse volume, a rota teria de virar assíncrona de verdade (`async def`).

### F3 Relatório de temas: assíncrono (Asynchronous Request-Reply com polling)

- **Alguém está esperando agora?** Não. O contrato diz que "ninguém fica esperando olhando para ele".
- **Cabe no orçamento de latência?** Não, e por muito. O mês inteiro são 34 chamadas de uns 10 s; em sequência dá perto de 5 minutos e meio, contra os 30 s da borda.
- **É consumível aos poucos?** Não. O relatório é uma agregação: os temas e as contagens só estão certos quando o último lote entra.

Sem ninguém esperando e sem caber em nenhuma conexão razoável, o trabalho sai do ciclo da requisição. Streaming não serviria: manteria uma conexão aberta por minutos para entregar um resultado que só faz sentido inteiro.

Contrato:

```
POST /reports/topics                   -> 202, Location: /reports/topics/status/{id}, Retry-After: 5
GET  /reports/topics/status/{id}       -> 200 {"state": "pending"}
                                          200 {"state": "running", "progress": "1800/5000"}
                                          200 {"state": "failed", "reason": "..."}
                                          303, Location: /reports/topics/{id}     quando termina
GET  /reports/topics/{id}              -> 200 com o relatório
```

Polling, e não webhook, porque quem pede é um painel no navegador, que não expõe callback.

O trabalho roda numa thread da própria aplicação, com o estado dos trabalhos em memória (`app/helpdesk/jobs.py`). Não coloquei fila nem worker separado. O enunciado deixa fora de escopo sobreviver a um reinício com tarefa em andamento, e cada serviço a mais no compose é uma peça a operar e um ADR a justificar. O que eu perco está nas consequências.

Dentro do trabalho, os lotes rodam 4 de cada vez. O mês inteiro terminou em 88 s, com as 34 chamadas `topics` registradas no `/admin/calls`. A agregação é feita na ordem original dos lotes, para o resultado ser idêntico ao do processamento sequencial (o teste de caracterização compara com o snapshot da v1).

Uma tarefa nunca fica presa em `running`: cada chamada ao gateway tem timeout (15 s por tentativa no gateway, 50 s no cliente), e qualquer exceção leva a tarefa a `failed` com o motivo. Com os dois providers em `error_500`, a tarefa chegou a `failed` em 7 s; com os dois travados, em 51 s. Com só o primário travado, o relatório de um dia terminou pelo outro provider em 43 s.

Esses dois números saíram de um erro que a verificação final pegou. Na primeira versão eram 20 s e 40 s, e com o provider primário travado a tarefa falhava aos 40 s sem nunca tentar o outro provider: duas tentativas de 20 s no primário já consumiam todo o tempo do cliente. O timeout do cliente precisa cobrir as duas tentativas no primário e mais uma resposta normal do fallback (15 + 15 + 10 s, mais o backoff).

Isso também resolve a fricção "desistir não é cancelar": não existe mais uma requisição longa para a borda abandonar.

### F4 Extrair dados do pedido: síncrono

- **Alguém está esperando agora?** Sim, mas não uma pessoa: a automação de troca e devolução chama e usa o resultado na sequência.
- **Cabe no orçamento de latência?** Sim, 1,1 s.
- **É consumível aos poucos?** Não. São dois campos, e a automação precisa dos dois completos e validados.

Síncrono, com os mesmos timeouts da F1. A diferença está no que acontece na falha (ADR 0005): sem modelo `large`, a F4 responde `503` em vez de degradar. Em modo síncrono isso é o mais fácil para a automação tratar, porque o erro chega na mesma chamada.

### Timeouts, do mais curto para o mais longo

| camada | F1 e F4 | F2 | F3 (por lote) |
|---|---|---|---|
| gateway, por tentativa | 3 s | 4 s até o primeiro trecho | 15 s |
| cliente da aplicação | 12 s | 30 s entre trechos | 50 s |
| borda | 30 s sem bytes | 30 s sem bytes | não se aplica (o `POST` responde na hora) |

A regra que segui: cada camada desiste antes da camada acima dela, para que quem responde ao cliente seja sempre a aplicação, com um erro que explica o que houve, e nunca o `504` da borda.

## Consequências

A F2 e a F3 mudaram de contrato, de propósito, depois da tag `v2-decoupled`. Quem consumia a resposta síncrona precisa ser adaptado: o painel passa a fazer polling e a tela do atendente passa a ler SSE. Os testes de caracterização na `main` foram atualizados para o contrato novo, reaproveitando os mesmos snapshots de conteúdo.

O que o assíncrono em memória custa:

- reiniciar a aplicação perde os trabalhos em andamento e os relatórios prontos. O painel recebe `404` no status e precisa pedir de novo;
- só funciona com uma instância da aplicação. Com duas atrás de um balanceador, o status poderia cair na instância que não tem o trabalho;
- os relatórios prontos ficam em memória até o processo reiniciar. Não há expiração.

Qualquer um desses três virando problema real é o sinal para trocar a implementação de `ReportJobs` por uma com armazenamento externo (e aí sim, um serviço novo com ADR próprio). Como a feature depende da porta e não do dicionário em memória, a troca fica restrita a `jobs.py` e ao `main.py`.

## Evidência

Os comandos estão na seção "Fluxos" do README, e os cenários de falha em `tests/flows/test_flows.py`. Resultados que obtive pela borda:

| verificação | resultado |
|---|---|
| F1 normal | `200` em 1,1 s |
| F1 com o provider primário em `timeout` | `200` em 9,3 s, `classify` com sucesso na anthropic |
| F2 normal | primeiro trecho em 0,87 s, fim em 16,7 s |
| F2 com o primário em `midstream_error` | trechos, depois `event: error`, em 4,8 s |
| F3 mês inteiro | `202` em menos de 1 s, `done` em 88 s, `total_tickets` 5000, 34 chamadas `topics` |
| F3 com os dois providers em `error_500` | `failed` com motivo em 7 s |
| algum `504` da borda | nenhum |
