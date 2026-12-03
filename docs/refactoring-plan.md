# Plano de refatoração

Ponto de partida: a medição da `v1-coupled` (`metrics/results/v1-coupled.csv`).

| componente | Ca | Ce | I | A | D |
|---|---|---|---|---|---|
| classification | 1 | 3 | 0.75 | 0 | 0.25 |
| config | 6 | 0 | 0 | 0 | 1.00 |
| extraction | 1 | 3 | 0.75 | 0 | 0.25 |
| llm | 4 | 1 | 0.20 | 0 | 0.80 |
| main | 0 | 5 | 1.00 | 0 | 0 |
| report | 1 | 4 | 0.80 | 0 | 0.20 |
| schemas | 5 | 0 | 0 | 0 | 1.00 |
| suggestion | 1 | 3 | 0.75 | 0 | 0.25 |
| tickets | 1 | 1 | 0.50 | 0 | 0.50 |

Três componentes estão na zona de dor (A < 0,5, I < 0,5 e D ≥ 0,5): `config`, `llm` e `schemas`. O `tickets` está na borda (I = 0,5, D = 0,5).

O número bate com o que o diagnóstico mostrou na prática. O `llm` é concreto, conhece os dois SDKs e é importado pelas quatro features: quando a Anthropic caiu, `suggestion` e `report` caíram junto porque dependem direto de `call_anthropic`. O `config` guarda o nome do modelo físico e é importado por seis módulos, por isso trocar um modelo é mexer em código que todo mundo importa.

## Componentes-alvo e estratégia

| componente | problema | estratégia |
|---|---|---|
| `llm` | concreto e muito importado (Ca 4), amarra as features ao SDK e ao provider | inverter a dependência: as features passam a depender de uma porta abstrata (`ports.LanguageModel`) e o código que fala com o gateway vira um adaptador que só o `main` conhece |
| `config` | concreto, Ca 6, mistura credencial, URL, modelo físico e parâmetro de negócio | reduzir Ca: sai tudo o que é do provider (vai para o gateway); o que sobrar é lido só pelo adaptador e pelo `tickets` |
| `classification`, `extraction`, `suggestion`, `report` | dependem de `llm` e `config` concretos | compor em vez de importar: cada feature recebe o modelo pelo construtor, montado no `main` |
| `tickets` | na borda da zona, lido direto pelo `report` | inverter: `report` depende de uma porta de leitura de tickets |
| `schemas` | zona de dor pela fórmula (Ca 5, A 0) | nenhuma. São tipos de valor do contrato HTTP. Vai declarado como estável por natureza no ADR da métrica |
| `main` | já é o ponto mais instável (I = 1), que é onde ele deve estar | vira o ponto de composição: é o único que conhece o adaptador |

## Critério de pronto

1. Nenhum componente na zona de dor, fora o `schemas`.
2. Nenhuma feature importa o componente que chama o gateway. Só o `main` importa.
3. `grep -rE "gpt-fake|claude-fake|FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY" app/` vazio.
4. Suíte de caracterização passando sem nenhuma alteração.

## Ordem

1. Subir o gateway com os quatro nomes lógicos apontando para os mesmos modelos `large` de hoje.
2. Piloto em um componente só: `classification`. É a feature mais simples e a mais rápida de testar (1 s por chamada).
3. Medir. Se o piloto confirmar a estratégia, escalar para as outras três features, depois `tickets` e `config`.

## Piloto: `classification`

Fiz o piloto à mão, para entender a forma do código antes de entregar o resto a um agente. O que mudou: criei `ports.py` com o protocolo `LanguageModel`, criei `gateway.py` com o cliente do gateway, transformei `classification` numa classe que recebe o modelo pelo construtor e passei a montar tudo no `main`. As outras três features ficaram como estavam, ainda no `llm` antigo.

A suíte de caracterização passou inteira (18 testes) e o `/admin/calls` mostrou as chamadas de `classify` chegando ao `gpt-fake-large` pelo gateway.

Medição antes e depois (só as linhas que mudaram, o CSV completo está em `metrics/results/pilot.csv`):

| componente | antes (Ca / Ce / I / A / D) | depois (Ca / Ce / I / A / D) |
|---|---|---|
| classification | 1 / 3 / 0.75 / 0 / 0.25 | 1 / 2 / 0.67 / 0 / 0.33 |
| llm | 4 / 1 / 0.20 / 0 / 0.80 | 3 / 1 / 0.25 / 0 / 0.75 |
| config | 6 / 0 / 0 / 0 / 1.00 | 6 / 0 / 0 / 0 / 1.00 |
| main | 0 / 5 / 1.00 / 0 / 0 | 0 / 6 / 1.00 / 0 / 0 |
| ports (novo) | | 1 / 0 / 0 / 1.00 / 0 |
| gateway (novo) | | 1 / 1 / 0.50 / 0 / 0.50 |

## Revisão do plano (depois do piloto)

O piloto confirmou a ideia central (porta abstrata e composição no `main`), mas a medição derrubou três pontos do plano original.

**1. Reduzir o Ca do `config` não tira ele da zona.** No piloto o `config` continuou com Ca 6: a `classification` parou de importar, mas o `gateway` começou. Fiz a conta para o fim do plano original, com só o adaptador e o `tickets` importando: Ca 2, Ce 0, I = 0, D = 1. Um módulo concreto que não importa ninguém tem I = 0 com qualquer Ca maior que zero. A estratégia "reduzir Ca" estava errada para ele. O que resolve é o `config` deixar de existir como módulo compartilhado: com o gateway, sobram dois valores de ambiente (URL e chave do gateway) e três parâmetros (arquivo de tickets, tamanho do lote, limite de tokens de saída). Isso é configuração de montagem, e o lugar dela é o ponto de composição. O `main` lê o ambiente e entrega os valores pelos construtores.

**2. O adaptador do gateway ficaria na zona de dor assim que o `config` saísse.** Hoje ele está em I = 0,5 só porque importa o `config`. Sem esse import ele vira Ce 0, I = 0, D = 1, e é justamente o componente que o enunciado diz que não pode ser exceção. A correção é o adaptador declarar a porta que implementa (`class GatewayModel(LanguageModel)`), em vez de contar com tipagem estrutural. Pensei bastante se isso não era mexer no código para agradar a fórmula. Concluí que não: é a forma clássica da inversão de dependência (o detalhe depende da abstração), e tem um ganho concreto, que é o erro aparecer no adaptador quando a porta mudar, e não só na hora de montar no `main`. O mesmo vale para o leitor de tickets, que passa a implementar uma porta `TicketSource`.

**3. "D menor" não serve como critério para as features.** A `classification` foi de D 0,25 para 0,33, ou seja, piorou no número. Só que ela trocou duas dependências concretas (`llm` e `config`) por uma abstrata (`ports`), que é exatamente o que eu queria. O critério de pronto continua sendo o da zona de dor, e acrescento a verificação explícita do que cada feature importa.

Estrutura-alvo da `v2-decoupled` depois da revisão:

| componente | papel | importa |
|---|---|---|
| `ports` | protocolos `LanguageModel` e `TicketSource` | nada |
| `gateway` | `GatewayModel(LanguageModel)`, único lugar com SDK | `ports` |
| `tickets` | `TicketFile(TicketSource)`, lê o JSONL | `ports` |
| `classification`, `extraction`, `suggestion`, `report` | uma classe por feature, recebe as portas no construtor | `ports`, `schemas` |
| `schemas` | tipos do contrato HTTP | nada |
| `main` | lê o ambiente, monta tudo, declara as rotas | todos |

`llm` e `config` deixam de existir.

Critério de pronto revisado:

1. Nenhum componente na zona de dor, fora o `schemas`.
2. Nenhuma feature importa `gateway` nem `tickets`. Só o `main` importa os dois.
3. `grep -rE "gpt-fake|claude-fake|FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY|sk-fake|sk-ant" app/` vazio, e o serviço `app` sem `env_file`.
4. Suíte de caracterização passando sem alteração (`git diff v1-coupled -- tests/characterization/` vazio).
5. `/admin/calls` mostrando as quatro tarefas chegando aos mesmos modelos `large` de antes.

## Handoff para o agente

Com o piloto feito e o plano revisado, entreguei a escala da refatoração a um agente de IA (Claude Code, com o modelo Sonnet rodando como subagente). O piloto eu fiz à mão de propósito: queria que o agente tivesse um exemplo pronto da forma do código para copiar, e não uma descrição.

**O que entreguei ao agente**

- Este plano, com a seção de revisão e a tabela da estrutura-alvo.
- O código do piloto (`ports.py`, `gateway.py` e `classification.py` já convertidos) como referência de estilo.
- A lista fechada do que cada arquivo deveria virar, incluindo o que apagar (`llm.py`, `config.py`), a dependência `anthropic` a remover e a mudança no serviço `app` do compose.
- As restrições: comportamento externo idêntico; nada de retry, timeout, streaming, tratamento de erro novo ou log (isso é da etapa seguinte e mudaria o que a suíte fixou); não tocar em `provider-fake/`, `edge/`, `data/`, `tests/`, `metrics/`, `docs/` e `gateway/`; não rodar nenhum comando git que altere estado.
- A instrução de parar e reportar se algo do plano fosse contraditório, em vez de improvisar.

**Como aceitei ou rejeitei**

Pedi ao agente a saída crua de seis verificações e não aceitei o relatório dele como prova: rodei tudo de novo eu mesmo depois que ele terminou.

| verificação | critério | resultado |
|---|---|---|
| `pytest tests/characterization -q` | 18 passando, sem tocar nos testes | 18 passed |
| `git diff v1-coupled -- tests/ provider-fake/ edge/ data/` | vazio | vazio |
| `python metrics/coupling.py app/helpdesk v2-decoupled` | ninguém na zona de dor além de `schemas` | só `schemas` |
| `grep -rnE "gpt-fake\|claude-fake\|FAKE_OPENAI_KEY\|FAKE_ANTHROPIC_KEY\|sk-fake\|sk-ant" app/` | vazio | vazio |
| `docker compose exec app env \| grep -iE "FAKE\|sk-"` | só a chave do gateway | só `GATEWAY_API_KEY` |
| `/admin/calls` depois da suíte | as quatro tarefas nos mesmos modelos `large` da v1 | `classify` e `extract` em `gpt-fake-large`, `suggest` e `topics` em `claude-fake-large`, todas com status 200 |

Além disso li o diff inteiro, arquivo por arquivo. A métrica e os testes dizem que a estrutura e o comportamento estão certos, mas não dizem se o agente inventou coisa a mais. Não inventou: o diff ficou em 102 linhas adicionadas e 105 removidas, sem nada fora da lista.

Medição final da `v2-decoupled`:

| componente | Ca | Ce | I | A | D |
|---|---|---|---|---|---|
| classification | 1 | 2 | 0.67 | 0 | 0.33 |
| extraction | 1 | 2 | 0.67 | 0 | 0.33 |
| gateway | 1 | 1 | 0.50 | 0 | 0.50 |
| main | 0 | 7 | 1.00 | 0 | 0 |
| ports | 6 | 0 | 0 | 1.00 | 0 |
| report | 1 | 2 | 0.67 | 0 | 0.33 |
| schemas | 5 | 0 | 0 | 0 | 1.00 |
| suggestion | 1 | 2 | 0.67 | 0 | 0.33 |
| tickets | 1 | 1 | 0.50 | 0 | 0.50 |

**O que eu faria diferente**

O agente acertou de primeira, e acho que foi por causa do piloto e da lista fechada, não por sorte. Na primeira versão do plano (antes da revisão) a instrução seria "reduza o Ca do `config`". Minha aposta é que ele cumpriria a instrução ao pé da letra e o `config` continuaria na zona de dor. Quem pegou esse erro foi a medição do piloto, antes de o agente entrar.

## Segundo handoff: os fluxos da `main`

Usei o mesmo esquema depois da tag `v2-decoupled`, para a mudança de modo de execução (F2 em streaming, F3 assíncrona, timeouts e `503`). Antes de entregar, testei eu mesmo, direto no gateway, o que dependia de comportamento da ferramenta: como o LiteLLM entrega um erro no meio do stream, quantas tentativas ele faz por destino e quanto tempo leva cada cenário de falha. Esses fatos foram no briefing como dados, para o agente não precisar adivinhar.

O critério de aceite foi: suíte de caracterização atualizada para o contrato novo com os mesmos snapshots de conteúdo, testes novos em `tests/flows/` cobrindo cada requisito de experiência e cada cenário de falha pela borda, métrica sem ninguém novo na zona de dor (com a instrução de reportar, e não de acrescentar import, se alguém caísse lá) e os mesmos `grep` de antes.

Aceitei o código, com duas ressalvas minhas depois da revisão. Removi um tipo que ficou sem uso em `schemas.py`. E a verificação final num clone limpo pegou um erro que era meu, não do agente: os timeouts que eu tinha definido para o relatório (20 s por tentativa no gateway, 40 s no cliente) faziam a tarefa falhar com o provider primário travado sem nunca chegar ao fallback. Os testes passavam, porque o cenário "provider do relatório em `timeout`" não estava na lista que eu entreguei. Corrigi os números (15 s e 50 s) e registrei no ADR 0004. A lição é a mesma do piloto: o agente cumpre o que está escrito, e o que não está no critério de aceite ninguém confere.
