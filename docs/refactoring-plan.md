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
