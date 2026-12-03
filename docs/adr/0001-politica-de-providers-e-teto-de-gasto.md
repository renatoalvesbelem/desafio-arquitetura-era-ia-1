# 0001. Aceitar dois providers de IA e fixar um teto mensal de gasto por produto

- Status: aceita
- Data: 2026-12-02
- Nível: corporativa

## Contexto

O helpdesk colocou IA em quatro pontos do atendimento sem que ninguém tivesse decidido, no nível da empresa, de quem se compra modelo e quanto se pode gastar. Cada feature escolheu o provider que "funcionou melhor no teste". O resultado, três meses depois:

- duas features dependem só da OpenAI e duas só da Anthropic. Qualquer um dos dois fora do ar para metade do helpdesk (reproduzido no diagnóstico);
- as chaves dos dois providers estão no ambiente da aplicação;
- não existe limite de gasto. Um relatório que o cliente abandonou depois do `504` continuou consumindo tokens por minutos.

Essa decisão não é do time do helpdesk. Contrato com fornecedor, risco de dependência e orçamento são assuntos de quem responde pela empresa (diretoria de tecnologia, financeiro, jurídico por causa dos dados de clientes nos tickets), e valem para qualquer produto que venha a usar IA.

## Opções consideradas

1. Deixar cada time escolher provider e controlar o próprio gasto. É o que existe hoje.
2. Padronizar em um único provider. Simplifica contrato e operação, mas transforma a indisponibilidade dele em indisponibilidade da empresa.
3. Homologar um conjunto pequeno de providers, exigir que toda capacidade tenha equivalente em mais de um, e dar a cada produto um teto mensal.

## Decisão

Opção 3, com três regras:

1. **Providers aceitos: OpenAI e Anthropic.** Um terceiro provider entra por revisão deste ADR, não por decisão de um time.
2. **Nenhuma capacidade em produção depende de um provider só.** Toda capacidade precisa de um destino equivalente no outro provider homologado. É isso que permite o fallback técnico do ADR 0005.
3. **Todo produto que usa IA tem um teto mensal de gasto, aplicado por mecanismo, não por planilha.** Para o helpdesk o teto é de US$ 100 por mês.

Um corolário das regras 1 e 3: nenhum serviço de produto guarda credencial de provider. As chaves ficam em um ponto central (o gateway do ADR 0002), que é onde o teto é aplicado.

A conta do teto do helpdesk, com os preços e os tokens que medi no provider simulado:

| item | tokens por chamada (entrada / saída) | custo por chamada | volume mensal estimado | custo mensal |
|---|---|---|---|---|
| F1 classificar | 29 / 13 | US$ 0,0002 | 5.000 tickets | US$ 1,00 |
| F4 extrair | 29 / 13 | US$ 0,0002 | 5.000 tickets | US$ 1,00 |
| F2 sugerir | 29 / 613 | US$ 0,0093 | 5.000 tickets | US$ 46,50 |
| F3 relatório do mês | 34 lotes de 6.700 / 360 | US$ 0,87 por relatório | 4 relatórios | US$ 3,50 |
| total | | | | cerca de US$ 52 |

O teto de US$ 100 dá mais ou menos o dobro do uso esperado: absorve um mês de pico e ainda corta um laço descontrolado bem antes de virar problema financeiro.

## Consequências

O time do helpdesk perde a liberdade de testar um provider novo direto em produção, e ganha um plano B obrigatório para cada feature.

Manter duas contas de provider custa mais do que manter uma (dois contratos, duas faturas, duas revisões de privacidade). A empresa paga isso para que a queda de um fornecedor seja latência a mais, e não atendimento parado.

Quando o teto estoura, o produto para de usar IA até alguém decidir aumentar. Isso é intencional, mas exige um alerta antes do teto e alguém com autoridade para aumentar. Quem é essa pessoa precisa ficar definido fora deste repositório.

A regra 2 só vale enquanto existirem modelos equivalentes nos dois providers. Se uma capacidade futura só existir em um deles, este ADR precisa de uma exceção registrada.

## Evidência

```
docker compose exec app env | grep -iE "fake|sk-"      # a aplicação só tem a chave do gateway
grep -n "max_budget" gateway/keys.json                 # teto de 100 na chave helpdesk-app
grep -n -A1 "fallbacks:" gateway/config.yaml           # toda capacidade com destino no outro provider
```

Um provider inteiro fora: `curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" -d '{"provider": "openai", "mode": "error_500"}'` e as quatro features continuam respondendo.
