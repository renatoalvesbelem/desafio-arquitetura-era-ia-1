# 0003. Nomear capacidades lógicas por feature e mapear para modelos físicos no gateway

- Status: aceita
- Data: 2026-12-02
- Nível: solução

## Contexto

Na `v1-coupled` o nome do modelo físico está em `app/helpdesk/config.py` (`CLASSIFICATION_MODEL = "gpt-fake-large"` e os outros três). Demonstrei a dor trocando o modelo da F1 para `gpt-fake-mini`: foi preciso editar o arquivo e reconstruir a imagem, 15 s de rebuild com a aplicação reiniciando.

Com o gateway na frente (ADR 0002), a aplicação precisa de um nome para pedir. A pergunta é qual a granularidade desse nome.

O que medi no provider simulado e que pesa aqui:

| tarefa | `large` | `mini` |
|---|---|---|
| classify | 1,2 s, mesma saída | 0,4 s, mesma saída |
| extract | `#605065` e `smartwatch` | `#530720` (a nota fiscal) e produto `null` |
| suggest | 2.451 caracteres em 16,2 s | 1.091 caracteres em 2,1 s |
| topics | mesma saída | mesma saída |

As quatro tarefas têm perfis diferentes de latência, custo e tolerância a modelo pior. Elas não vão querer o mesmo modelo para sempre.

## Opções consideradas

1. Um nome só para tudo (`helpdesk-llm`). Simples, mas trocar o modelo de uma feature troca o de todas.
2. Nomes por tamanho (`large`, `mini`). A aplicação continuaria decidindo qual tamanho usar, que é justamente a decisão que quero tirar dela.
3. Um nome por capacidade de negócio, um para cada feature.

## Decisão

Opção 3. A aplicação conhece quatro nomes, definidos no ponto de composição (`app/helpdesk/main.py`), e mais nada:

| capacidade | feature | primário | fallback técnico (`-alt`) | modelo fraco (`-economy`) |
|---|---|---|---|---|
| `ticket-classification` | F1 | `gpt-fake-large` (openai) | `claude-fake-large` (anthropic) | `gpt-fake-mini` |
| `reply-suggestion` | F2 | `claude-fake-large` (anthropic) | `gpt-fake-large` (openai) | `gpt-fake-mini` |
| `topics-report` | F3 | `claude-fake-large` (anthropic) | `gpt-fake-large` (openai) | `gpt-fake-mini` |
| `order-extraction` | F4 | `gpt-fake-large` (openai) | `claude-fake-large` (anthropic) | não tem |

Os primários são os mesmos da v1, para a `v2-decoupled` não mudar comportamento. Os destinos `-alt` e `-economy` são nomes internos do gateway, usados só na cadeia de fallback (ADR 0005). A aplicação não os conhece e a chave dela nem tem permissão para chamá-los direto.

O `-economy` usa o `gpt-fake-mini` nas três capacidades por ser o mais barato dos dois `mini` (US$ 0,15 e 0,60 por milhão de tokens, contra 0,80 e 4,00 do `claude-fake-mini`).

Uma coisa que a tabela de medição sugere e que deixei de fora de propósito: `classify` e `topics` dão a mesma saída no `mini`, então daria para usar o `mini` como primário e economizar. Não fiz porque a equivalência que observei é do simulador, em poucos exemplos, e a decisão de baixar o modelo padrão de uma feature merece uma avaliação de qualidade que está fora deste desafio. O que este ADR garante é que, quando essa avaliação existir, a troca é uma linha de configuração.

## Consequências

Trocar o modelo de uma feature é editar um bloco de `gateway/config.yaml` e rodar `docker compose restart gateway`. A aplicação não reinicia.

O custo é manter a tabela acima em dois lugares que precisam andar juntos: os quatro nomes no `main.py` e os blocos no `config.yaml`. Um nome errado só aparece em tempo de execução, como erro do gateway. Com quatro nomes eu aceito; com quarenta valeria um teste de contrato.

Uma feature nova que use IA precisa de uma capacidade nova no gateway antes de ir para produção, o que é um atrito intencional: obriga a decidir primário, fallback e modelo fraco antes de ter tráfego.

## Evidência

```
grep -rE "gpt-fake|claude-fake" app/        # vazio
grep -n "model_name" gateway/config.yaml    # os 4 nomes e os destinos -alt / -economy
```

Troca de modelo sem tocar na aplicação: roteiro na seção "Troca de modelo" do README.
