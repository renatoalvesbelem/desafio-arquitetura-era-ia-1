# 0002. Colocar um AI Gateway (LiteLLM Proxy) entre a aplicação e os providers

- Status: aceita
- Data: 2026-12-02
- Nível: solução

## Contexto

Na `v1-coupled` a aplicação fala direto com os dois providers. O diagnóstico mostrou o custo disso:

- com a Anthropic em `error_500`, F2 e F3 responderam `500` em 1,3 s, depois de 3 tentativas cada (o retry padrão do SDK), sem nenhum plano B;
- com a OpenAI em `timeout`, F1 e F4 ficaram 30 s penduradas até a borda devolver `504`. O timeout padrão dos SDKs é de 600 s com 2 retries, muito acima dos 30 s da borda;
- trocar o modelo da F1 exigiu editar `app/helpdesk/config.py` e reconstruir a imagem (15 s de rebuild e restart, com a aplicação fora do ar);
- as duas chaves de provider estão no ambiente da aplicação.

Na medição, isso aparece em `llm` (Ca 4, D 0,80) e `config` (Ca 6, D 1,00): dois módulos concretos, cheios de detalhe de provider, importados por quase tudo.

## Opções consideradas

1. Manter os SDKs na aplicação e escrever na mão timeout, retry, fallback, orçamento e limite. Resolve a resiliência, mas a credencial e o nome do modelo continuam dentro do serviço, e cada serviço novo que usar IA repete o trabalho.
2. Uma biblioteca de roteamento dentro do processo da aplicação (o próprio LiteLLM como SDK). Unifica o formato, mas trocar modelo continua sendo deploy da aplicação e não existe um lugar único para chave e orçamento.
3. Um gateway self-hosted como serviço separado, com a aplicação falando só com ele. Candidatos: LiteLLM Proxy, Portkey Gateway, Kong AI Gateway.
4. Um gateway SaaS. Descartado pelo enunciado (o avaliador sobe tudo local) e porque levaria os tickets dos clientes para mais um terceiro.

## Decisão

Opção 3, com o LiteLLM Proxy (`ghcr.io/berriai/litellm:v1.102.1`), rodando como serviço `gateway` no compose, com a configuração versionada em `gateway/`.

Escolhi o LiteLLM por três motivos práticos: ele traduz o formato Messages da Anthropic para Chat Completions, então a aplicação passa a usar um SDK só; chave virtual, orçamento, limite de requisições, retry e fallback são configuração, não código; e é a ferramenta vista no curso, com a configuração mínima já testada contra o `provider-fake`. O Portkey open source não tem orçamento por chave sem o plano pago, e o Kong é bem mais pesado de operar para quatro rotas.

Posição: o gateway fica entre a aplicação e os providers, na rede interna do compose. O caminho de uma requisição é `cliente → edge → app → gateway → provider`. Só o gateway conhece as chaves `FAKE_OPENAI_KEY` e `FAKE_ANTHROPIC_KEY`; a aplicação recebe `GATEWAY_URL` e uma chave virtual. A porta 4000 do gateway fica exposta no host só para o roteiro de governança e para inspeção; em produção ela não seria pública.

## Consequências

Fica melhor: a aplicação pede uma capacidade pelo nome e não sabe mais qual provider responde; trocar modelo é editar `gateway/config.yaml` e reiniciar o gateway; credencial, custo e limites saem do serviço.

Fica pior: mais um salto de rede e mais um ponto único de falha. O salto não apareceu na medição: a F1 pela borda levou 1,09 a 1,12 s na `v1-coupled` e 1,10 s na `v2-decoupled`, dentro do ruído, porque os 800 ms até o primeiro token dominam. Se o gateway cair, as quatro features caem. Aceitei isso porque hoje qualquer provider fora já derruba metade delas, e o gateway é uma peça sem estado de negócio, fácil de replicar.

Passa a ser preciso operar: o gateway e o banco dele (ADR 0008), e manter a tabela de preços dos modelos na configuração, porque sem ela o orçamento não funciona.

## Evidência

```
docker compose exec app env | grep -iE "fake|sk-"     # só GATEWAY_API_KEY
grep -rE "gpt-fake|claude-fake" app/                  # vazio
curl -s "localhost:8090/admin/calls?last=5"           # chamadas chegam ao provider vindas do gateway
```
