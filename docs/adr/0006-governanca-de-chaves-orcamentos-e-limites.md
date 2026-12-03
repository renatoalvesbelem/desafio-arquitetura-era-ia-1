# 0006. Uma chave virtual por consumidor, com orçamento e limite de requisições no gateway

- Status: aceita
- Data: 2026-12-02
- Nível: solução

## Contexto

Na v1 a aplicação carrega as duas chaves de provider e ninguém limita nada. O diagnóstico mostrou o risco concreto: o relatório do mês recebeu `504` da borda em 30 s e a aplicação continuou chamando o provider. Acompanhei o `/admin/calls`: no momento do `504` eram 5 chamadas `topics`; três minutos e meio depois eram 26, com 172 mil tokens de entrada consumidos para um cliente que já tinha ido embora. Um painel com retry automático no navegador multiplicaria isso sem ninguém perceber.

O ADR 0001 fixa o teto mensal do helpdesk. Este ADR decide como ele é aplicado.

## Opções consideradas

1. Contar tokens e gasto dentro da aplicação. Cada serviço teria de reimplementar, e a aplicação que gasta seria a mesma que se fiscaliza.
2. Uma chave virtual única para tudo o que fala com o gateway.
3. Uma chave virtual por consumidor, cada uma com seu orçamento, seu limite e sua lista de capacidades permitidas.

## Decisão

Opção 3, no gateway. As chaves estão declaradas em `gateway/keys.json` e são criadas na subida (ADR 0008):

| chave (alias) | quem usa | capacidades | orçamento | limite |
|---|---|---|---|---|
| `helpdesk-app` | a aplicação | as quatro | US$ 100 a cada 30 dias | 600 requisições por minuto |
| `demo-orcamento` | roteiro de governança | `ticket-classification` | US$ 0,0003 | sem limite |
| `demo-limite-rpm` | roteiro de governança | `ticket-classification` | sem orçamento | 2 requisições por minuto |

A chave da aplicação só pode chamar os quatro nomes lógicos. Os destinos `-alt` e `-economy` são alcançados pelo fallback do gateway, não por pedido direto.

Os 600 por minuto da aplicação são folga sobre o pico que estimei: 5.000 tickets por mês dão uns 10 por hora útil, e cada ticket gera até 3 chamadas (F1, F2, F4); o relatório do mês faz 34 chamadas com 4 em paralelo. O limite existe para segurar um laço descontrolado, não para o uso normal.

As duas chaves de demonstração existem porque o avaliador precisa ver a recusa acontecer sem gastar US$ 100 de tokens simulados nem disparar 600 requisições. Elas têm o mesmo mecanismo da chave real, com números pequenos.

O gateway não conhece o preço dos modelos simulados. Declarei `input_cost_per_token` e `output_cost_per_token` em cada bloco do `config.yaml`, com os valores do README do provider. Sem isso o custo calculado é zero e o orçamento nunca estoura, como o próprio README do provider avisa.

O que a aplicação faz quando o gateway recusa: o adaptador trata a recusa como modelo indisponível, e a feature responde `503` com `detail` (F1, F4, e F2 antes do primeiro trecho) ou a tarefa do relatório vai para `failed` com o motivo.

## Consequências

Orçamento estourado derruba as quatro features de uma vez, porque elas dividem a chave `helpdesk-app`. É o comportamento que o ADR 0001 pede (teto é teto), mas significa que o alerta de 80% do orçamento precisa existir antes de isso ir para produção. Uma evolução natural é separar o relatório numa chave própria, para um relatório caro não tirar o atendimento do ar. Não fiz agora porque exigiria a aplicação escolher a chave por feature, e nenhum requisito pede.

O gasto é contabilizado depois de cada resposta, então a chamada que cruza o teto ainda passa; a recusa vem na seguinte. Com US$ 0,00014 por classificação e teto de US$ 0,0003, as três primeiras passam (o gasto vai a 0,00042) e a quarta é recusada.

## Evidência

Roteiro completo na seção "Roteiro de governança" do README. Resultado que obtive:

```
orçamento:  1 -> 200   2 -> 200   3 -> 200   4 -> 429 "Budget has been exceeded! ... Current cost: 0.00042, Max budget: 0.0003"
            chamadas no provider: 3
limite:     1 -> 200   2 -> 200   3 -> 429 "Rate limit exceeded ... Limit type: requests"   4 -> 429
            chamadas no provider: 2 a mais (5 no total)
```
