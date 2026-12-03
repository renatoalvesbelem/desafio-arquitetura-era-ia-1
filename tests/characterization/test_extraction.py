import pytest

ROUTE = "/tickets/extraction"

CASES = [
    # pedido e produto presentes; a nota fiscal vem antes e não pode ser confundida com o pedido
    ("TK-00002",
     "Tenho aqui a nota fiscal 530720. O smartwatch veio quebrado na caixa, pedido #605065.",
     "#605065", "smartwatch"),
    ("TK-00042", "Meu pedido #481516 não chegou e já passou do prazo, urgente", "#481516", None),
    ("TK-10010", "Quero devolver a cafeteira elétrica, me arrependi da compra", None, "cafeteira elétrica"),
    ("TK-10011", "Não consigo aplicar o cupom de desconto", None, None),
]


@pytest.mark.parametrize("ticket_id,text,order_number,product", CASES)
def test_extrai_dados_do_pedido(api, ticket_id, text, order_number, product):
    response = api.post(ROUTE, json={"ticket_id": ticket_id, "text": text})

    assert response.status_code == 200
    assert response.json() == {"ticket_id": ticket_id, "order_number": order_number, "product": product}


def test_sem_texto_e_recusado(api):
    response = api.post(ROUTE, json={"ticket_id": "TK-10012"})

    assert response.status_code == 422
    erro = response.json()["detail"][0]
    assert erro["loc"] == ["body", "text"]
    assert erro["type"] == "missing"
