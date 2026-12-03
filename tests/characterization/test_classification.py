import pytest

ROUTE = "/tickets/classification"

CASES = [
    ("TK-00042", "Meu pedido #481516 não chegou e já passou do prazo, urgente", "delivery", "high"),
    ("TK-10001", "Fui cobrado duas vezes no cartão", "payment", "high"),
    ("TK-10002", "Gostaria de saber como faço para trocar o tênis por outro tamanho", "exchange_return", "low"),
    ("TK-10003", "O liquidificador parou de funcionar depois de uma semana", "product_defect", "medium"),
    ("TK-10004", "Esqueci a senha do meu cadastro", "other", "medium"),
]


@pytest.mark.parametrize("ticket_id,text,category,priority", CASES)
def test_classifica_ticket(api, ticket_id, text, category, priority):
    response = api.post(ROUTE, json={"ticket_id": ticket_id, "text": text})

    assert response.status_code == 200
    assert response.json() == {"ticket_id": ticket_id, "category": category, "priority": priority}


def test_texto_vazio_e_recusado(api):
    response = api.post(ROUTE, json={"ticket_id": "TK-10005", "text": ""})

    assert response.status_code == 422
    erro = response.json()["detail"][0]
    assert erro["loc"] == ["body", "text"]
    assert erro["type"] == "string_too_short"


def test_sem_ticket_id_e_recusado(api):
    response = api.post(ROUTE, json={"text": "pedido atrasado"})

    assert response.status_code == 422
    erro = response.json()["detail"][0]
    assert erro["loc"] == ["body", "ticket_id"]
    assert erro["type"] == "missing"
