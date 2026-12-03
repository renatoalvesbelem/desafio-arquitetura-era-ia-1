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
