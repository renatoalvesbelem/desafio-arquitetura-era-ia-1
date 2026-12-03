ROUTE = "/tickets/reply-suggestion"


def test_sugere_resposta_completa(api, snapshot):
    esperado = snapshot("suggestion_TK-00042")

    response = api.post(ROUTE, json={"ticket_id": "TK-00042",
                                     "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente"})

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == esperado


def test_ticket_id_vazio_e_recusado(api):
    response = api.post(ROUTE, json={"ticket_id": "", "text": "pedido atrasado"})

    assert response.status_code == 422
    erro = response.json()["detail"][0]
    assert erro["loc"] == ["body", "ticket_id"]
    assert erro["type"] == "string_too_short"
