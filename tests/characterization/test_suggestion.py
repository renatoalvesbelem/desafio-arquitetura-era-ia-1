import json

ROUTE = "/tickets/reply-suggestion"


def le_eventos(texto: str) -> list[tuple[str, dict]]:
    eventos = []
    for bloco in texto.split("\n\n"):
        if not bloco:
            continue
        evento, dados = "message", None
        for linha in bloco.split("\n"):
            if linha.startswith("event: "):
                evento = linha[len("event: "):]
            elif linha.startswith("data: "):
                dados = json.loads(linha[len("data: "):])
        eventos.append((evento, dados))
    return eventos


def test_sugere_resposta_completa(api, snapshot):
    esperado = snapshot("suggestion_TK-00042")

    response = api.post(ROUTE, json={"ticket_id": "TK-00042",
                                     "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    eventos = le_eventos(response.text)
    *trechos, final = eventos
    assert all(evento == "message" for evento, _ in trechos)
    assert "".join(dados["chunk"] for _, dados in trechos) == esperado["suggestion"]
    assert final == ("end", {"ticket_id": esperado["ticket_id"]})


def test_ticket_id_vazio_e_recusado(api):
    response = api.post(ROUTE, json={"ticket_id": "", "text": "pedido atrasado"})

    assert response.status_code == 422
    erro = response.json()["detail"][0]
    assert erro["loc"] == ["body", "ticket_id"]
    assert erro["type"] == "string_too_short"
