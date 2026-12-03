# 0007. Usar a zona de dor como critério de pronto e declarar `schemas` estável por natureza

- Status: aceita
- Data: 2026-12-02
- Nível: software

## Contexto

A refatoração precisava de um critério de pronto que não fosse opinião. Usei a Main Sequence com a régua fixa do enunciado, implementada em `metrics/coupling.py`: um componente por módulo `.py`, Ca e Ce contados por import entre componentes, I = Ce / (Ce + Ca), A = classes abstratas (Protocol ou ABC) sobre o total de classes, D = |A + I − 1|.

As três medições:

| componente | v1-coupled (I / A / D) | v2-decoupled (I / A / D) | main (I / A / D) |
|---|---|---|---|
| config | 0 / 0 / **1.00** | removido | removido |
| llm | 0.20 / 0 / **0.80** | removido | removido |
| schemas | 0 / 0 / **1.00** | 0 / 0 / **1.00** | 0 / 0 / **1.00** |
| tickets | 0.50 / 0 / 0.50 | 0.50 / 0 / 0.50 | 0.50 / 0 / 0.50 |
| classification | 0.75 / 0 / 0.25 | 0.67 / 0 / 0.33 | 0.67 / 0 / 0.33 |
| extraction | 0.75 / 0 / 0.25 | 0.67 / 0 / 0.33 | 0.67 / 0 / 0.33 |
| suggestion | 0.75 / 0 / 0.25 | 0.67 / 0 / 0.33 | 0.67 / 0 / 0.33 |
| report | 0.80 / 0 / 0.20 | 0.67 / 0 / 0.33 | 0.67 / 0 / 0.33 |
| main | 1.00 / 0 / 0 | 1.00 / 0 / 0 | 1.00 / 0 / 0 |
| ports | não existia | 0 / 1.00 / 0 | 0 / 0.60 / 0.40 |
| gateway | não existia | 0.50 / 0 / 0.50 | 0.50 / 0 / 0.50 |
| jobs | não existia | não existia | 0.50 / 0 / 0.50 |

Em negrito, quem está na zona de dor (A < 0,5, I < 0,5 e D ≥ 0,5).

## Opções consideradas

1. Critério "D de todo componente diminui". Descartado no piloto: a `classification` foi de 0,25 para 0,33 ao trocar duas dependências concretas por uma abstrata, que era o objetivo.
2. Critério "nenhum componente na zona de dor, sem exceção". Obrigaria a deformar `schemas`.
3. Critério "nenhum componente na zona de dor, fora os declarados estáveis por natureza, com justificativa", somado a uma regra de dependência verificável por leitura dos imports.

## Decisão

Opção 3.

**Critério de pronto:** nenhum componente na zona de dor além das exceções abaixo; nenhuma feature importa `gateway`, `tickets` ou `jobs`; só o `main` importa os três.

**Exceção declarada: `schemas`.** São os tipos de valor do contrato HTTP (pydantic): `TicketInput`, `Classification`, `OrderData`, `PeriodInput`, `Topic`, `TopicsReport`. Ele é concreto e muito importado (Ca 5), e por isso a fórmula dá D = 1. Mas a métrica mede risco de mudança se propagar, e esse módulo só muda quando o contrato do helpdesk muda, o que o enunciado trata como fixo. Quando mudar, a mudança tem de chegar a todas as features mesmo. Não tem comportamento, não tem dependência de biblioteca volátil, não fala com nada externo. Criar interfaces para tipos de dados só para subir o A seria desenhar o código para a fórmula.

É a única exceção. `gateway` e as quatro features não estão na lista e não precisam estar.

**Leitura do que mudou e por quê:**

- `llm` e `config` saíram da zona porque deixaram de existir. O `llm` foi substituído pela porta `LanguageModel` (em `ports`, abstrata e estável, que é onde um módulo muito importado deve estar) e pelo adaptador `gateway`, que só o `main` conhece. O `config` não tinha conserto por redução de Ca: um módulo concreto sem imports tem I = 0 com qualquer Ca maior que zero. O que era dele virou configuração do gateway (modelo, URL e chave do provider) ou valor passado pelo `main` nos construtores.
- As features foram de três ou quatro dependências concretas para duas (`ports` e `schemas`), uma delas abstrata. O D delas subiu de 0,25 para 0,33. Considero esse número pior uma leitura enganosa da fórmula: elas ficaram menos instáveis porque dependem de menos coisas.
- `ports` caiu de A = 1,00 na v2 para 0,60 na `main`. Entraram duas classes concretas: a exceção `ModelUnavailable` e o dataclass `ReportJob`. As duas fazem parte do contrato das portas (o erro que o modelo pode levantar, o registro que o repositório de trabalhos devolve), e separá-las num módulo à parte criaria mais um módulo concreto sem imports, direto na zona de dor. Com D = 0,40, `ports` continua fora da zona.
- `gateway`, `tickets` e `jobs` estão exatamente na fronteira (I = 0,5, D = 0,5). Estão fora da zona pela definição (a zona exige I < 0,5), mas quero registrar que é fronteira. O que os mantém ali é importarem a porta que implementam (`class GatewayModel(LanguageModel)`). No plano de refatoração expliquei por que considero essa herança explícita uma decisão de design e não um ajuste para a fórmula: o adaptador depender da abstração é a inversão de dependência na forma do livro, e o erro de contrato aparece no adaptador. Reconheço que, pela régua, um adaptador com tipagem estrutural (sem o import) cairia na zona com o mesmo comportamento em execução. A métrica não distingue os dois casos; o que distingue é que ninguém além do `main` importa esses três módulos, então uma mudança neles não se propaga.

## Consequências

O critério é verificável por qualquer pessoa em um comando, e a exceção é uma só.

A métrica olha imports, não comportamento. Ela não vê, por exemplo, que os nomes das capacidades no `main.py` precisam bater com o `gateway/config.yaml`. Esse acoplamento existe e está registrado no ADR 0003.

Se alguém mover as rotas para módulos próprios, o `main` deixa de ser o único ponto de composição e a regra "só o `main` importa o adaptador" precisa ser reescrita junto.

## Evidência

```
python metrics/coupling.py app/helpdesk main
grep -rnE "from \.(gateway|tickets|jobs) import" app/helpdesk/     # só aparece em main.py
```

Os CSVs e gráficos estão em `metrics/results/`. Rodar o script sobre um checkout de `v1-coupled` reproduz `v1-coupled.csv`.
