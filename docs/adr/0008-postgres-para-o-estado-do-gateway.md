# 0008. Usar um Postgres dedicado para o estado do gateway

- Status: aceita
- Data: 2026-12-02
- Nível: solução

## Contexto

O requisito 5 pede chave virtual, pelo menos uma chave com orçamento e uma com limite de requisições, e que as chaves existam sem passo manual. No LiteLLM, chave virtual e gasto acumulado por chave são guardados em banco: sem `database_url` o proxy só aceita a master key, e não existe orçamento por chave.

Esse é o único serviço que adicionei ao compose além de `app` e `gateway`.

## Opções consideradas

1. Sem banco, com a aplicação usando a master key do gateway. Não atende: não há chave por consumidor nem orçamento, e a aplicação ficaria com a chave que administra o gateway.
2. Controlar orçamento e limite dentro da aplicação. Devolve para cada serviço o que o gateway existe para centralizar.
3. Um Postgres só para o gateway (`gateway-db`).
4. Reaproveitar um banco da aplicação. A aplicação não tem banco, e misturar o estado do gateway com dado de negócio acoplaria os dois ciclos de vida.

## Decisão

Opção 3: serviço `gateway-db` (`postgres:16-alpine`), acessível só pelo gateway na rede do compose, sem porta publicada no host.

As chaves são criadas na subida do gateway: o `gateway/entrypoint.sh` inicia o LiteLLM e roda `gateway/bootstrap_keys.py`, que lê `gateway/keys.json` e chama `/key/generate` (ou `/key/update`, se a chave já existir). O healthcheck do gateway só passa depois disso, então quando o `docker compose up --wait` retorna as chaves já existem.

Não coloquei volume nomeado. O gasto acumulado some com `docker compose down`, o que deixa o roteiro de governança repetível para o avaliador. Em produção o banco teria volume e backup, porque perder o gasto acumulado é perder o controle do orçamento do mês.

## Consequências

Uma peça a mais para operar, e a primeira subida do gateway leva uns 25 s por causa das migrações do LiteLLM no banco (um restart depois disso leva 13 s). Em troca, chave, orçamento e limite ficam fora da aplicação e sobrevivem a um restart do gateway (que é como se troca um modelo).

## Evidência

```
docker compose ps gateway-db
docker compose logs gateway | grep chave        # "chave helpdesk-app criada"
```

O roteiro de governança do README só funciona com este serviço no ar.
