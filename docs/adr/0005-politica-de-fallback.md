# 0005. Fallback técnico para toda capacidade e modelo fraco decidido por feature

- Status: aceita
- Data: 2026-12-02
- Nível: solução

## Contexto

No diagnóstico, um provider em `error_500` derrubou as duas features que dependiam dele, e um provider em `timeout` segurou as outras duas por 30 s até o `504` da borda. Em nenhum caso havia segunda opção.

Dois fatos do provider simulado definem o que é possível:

- os modelos `large` dos dois providers dão a mesma saída para a mesma entrada. Trocar de um para o outro é invisível para quem consome;
- os `mini` são piores em parte das tarefas. Comparei as quatro tarefas nos dois tamanhos com o ticket "Tenho aqui a nota fiscal 530720. O produto veio quebrado na caixa, pedido #605065, era um smartwatch.":

| tarefa | `large` | `mini` |
|---|---|---|
| classify | `product_defect`, `medium` | igual |
| extract | pedido `#605065`, produto `smartwatch` | pedido `#530720`, produto `null` |
| suggest | 2.451 caracteres | 1.091 caracteres, mesmo tom, menos passos |
| topics | mesmos temas e contagens | igual |

No `extract`, o `mini` devolveu o número da nota fiscal como se fosse o pedido, no formato certo (`#` e seis dígitos). A validação de formato da aplicação não pega esse erro.

## Opções consideradas

Para o fallback técnico (outro `large`):

1. Não ter. É a situação da v1.
2. Ter para as features críticas.
3. Ter para todas.

Para o modelo fraco:

1. Ligar para todas as features ("uma resposta é melhor que nenhuma").
2. Não ligar para nenhuma.
3. Decidir por feature, olhando quem consome a resposta.

Onde implementar: no gateway (configuração) ou na aplicação (código).

## Decisão

**Fallback técnico: para todas as capacidades, no gateway.** Como os dois `large` são equivalentes, não existe motivo de produto para negar. A ordem em cada capacidade é primário, depois o `large` do outro provider.

**Retry e timeout: no gateway, um lugar só.** Cada destino recebe no máximo 2 tentativas (1 retry, com backoff exponencial do LiteLLM). O SDK da aplicação fica com `max_retries=0`. Se os dois tivessem retry, as tentativas se multiplicariam: 3 do SDK vezes 2 do gateway seriam 6 chamadas ao primário antes do fallback. Timeouts por capacidade, em `gateway/config.yaml`: 3 s para classificação e extração (o normal é 1,1 s), 15 s para um lote do relatório (o normal é 10 s), e 4 s até o primeiro trecho na sugestão em streaming (o normal é 0,9 s).

Desliguei o cooldown de deployments do LiteLLM (`disable_cooldowns: true`). Ele funciona como um circuit breaker, que está fora do escopo, e deixaria o número de tentativas por requisição dependente do histórico recente, difícil de conferir no `/admin/calls`.

**Modelo fraco: por feature.**

### F1 Classificar ticket: aceita o `mini`

O cliente está na tela esperando a confirmação da abertura. A saída do `mini` foi idêntica à do `large` em todos os casos que testei. Mesmo que a classificação venha pior em algum caso, um ticket aberto com categoria imprecisa é corrigido pelo atendente na triagem; um ticket que não abre é um cliente sem atendimento. Resposta pior é claramente melhor que nenhuma.

### F2 Sugerir resposta: aceita o `mini`

A sugestão do `mini` tem menos da metade do tamanho (1.091 contra 2.451 caracteres), com abertura e fechamento iguais e menos passos no meio. Quem consome é um atendente que lê e edita antes de enviar. Uma sugestão mais curta ainda poupa trabalho, e existe revisão humana entre o modelo e o cliente. Sem sugestão nenhuma, o atendente escreve do zero.

### F3 Relatório de temas: aceita o `mini`

A saída de `topics` foi idêntica nos dois tamanhos. É um relatório agregado para um painel interno: um tema classificado diferente em alguns tickets não muda a leitura do mês. E o relatório é assíncrono e caro de refazer (34 chamadas), então vale mais terminar com o `mini` do que falhar no meio.

### F4 Extrair dados do pedido: não aceita, falha explicitamente

É a única feature sem revisão humana, e o resultado alimenta uma automação de troca e devolução. O `mini` devolveu `#530720` (a nota fiscal) no lugar de `#605065`, e não identificou o produto. O número errado está no formato válido, então nada na aplicação barra. O efeito seria uma troca aberta para o pedido errado: frete, estoque e um cliente com o problema original ainda sem solução.

Aqui uma resposta pior é pior que nenhuma. Sem `large` disponível, a F4 responde `503` com `{"detail": ...}` e a automação trata como indisponibilidade (tenta depois ou manda para a fila manual). A capacidade `order-extraction` não tem destino `-economy` no gateway, então não existe caminho de configuração que leve a F4 a um `mini` por acidente.

### Resumo

| feature | 1º | 2º | 3º | sem nenhum `large` |
|---|---|---|---|---|
| F1 | `gpt-fake-large` | `claude-fake-large` | `gpt-fake-mini` | `200`, classificação pelo `mini` |
| F2 | `claude-fake-large` | `gpt-fake-large` | `gpt-fake-mini` | `200`, stream com a sugestão mais curta do `mini` |
| F3 | `claude-fake-large` | `gpt-fake-large` | `gpt-fake-mini` | tarefa chega a `done`, relatório feito pelo `mini` |
| F4 | `gpt-fake-large` | `claude-fake-large` | não tem | `503` com `detail`, nenhuma chamada a `mini` |

## Consequências

Um provider inteiro fora deixa de ser incidente para o helpdesk: vira latência a mais (duas tentativas falhas antes do fallback). Medi direto no gateway, com o primário em `error_500`: 3,0 s na classificação, contra 1,1 s no normal. Com o primário em `timeout`: 11,6 s.

A resposta não diz ao cliente qual modelo respondeu. Para F1, F2 e F3 isso foi uma escolha (o contrato das features é fixo); o registro fica no log do gateway. Se um dia a qualidade do `mini` na F2 virar reclamação, o caminho é um campo a mais no evento `end`.

O fallback não cobre falha no meio de um stream: depois que o primeiro trecho saiu, o gateway não troca de destino, e a F2 entrega um evento `error` (ADR 0004). Recomeçar em outro modelo duplicaria texto na tela do atendente.

Limitação que encontrei no LiteLLM: a cadeia de fallback é por grupo de modelo, e o retry é global do roteador (`num_retries`), não dá para ter um número de tentativas diferente por destino só com configuração. Aceitei 2 tentativas para todos, que cabe nos orçamentos de latência.

## Evidência

Primário em `error_500`:

```
curl -s -X POST localhost:8090/admin/reset
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider": "openai", "model": "gpt-fake-large", "mode": "error_500"}'
curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
  -d '{"ticket_id": "TK-00042", "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
curl -s "localhost:8090/admin/calls?last=5"
```

O `/admin/calls` mostra 2 chamadas `classify` com status 500 em `gpt-fake-large` e depois 1 com status 200 em `claude-fake-large`.

Sem nenhum `large` (some também `{"provider": "anthropic", "model": "claude-fake-large", "mode": "error_500"}`): a F1 responde `200` com a quinta chamada em `gpt-fake-mini`; a F4 responde `503` depois de 4 chamadas (2 em cada `large`) e nenhuma em `mini`.
