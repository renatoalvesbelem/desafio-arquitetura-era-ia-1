ROUTE = "/reports/topics"


def test_relatorio_de_um_dia(api, snapshot):
    esperado = snapshot("report_2026-08-01")

    response = api.post(ROUTE, json={"start": "2026-08-01", "end": "2026-08-01"})

    assert response.status_code == 200
    corpo = response.json()
    assert corpo == esperado
    assert corpo["total_tickets"] == sum(t["count"] for t in corpo["topics"])


def test_periodo_sem_tickets(api):
    response = api.post(ROUTE, json={"start": "2025-01-01", "end": "2025-01-31"})

    assert response.status_code == 200
    assert response.json() == {"start": "2025-01-01", "end": "2025-01-31", "total_tickets": 0, "topics": []}


def test_inicio_depois_do_fim_e_recusado(api):
    response = api.post(ROUTE, json={"start": "2026-08-10", "end": "2026-08-01"})

    assert response.status_code == 422
    assert response.json() == {"detail": "A data inicial é posterior à data final"}


def test_data_invalida_e_recusada(api):
    response = api.post(ROUTE, json={"start": "agosto", "end": "2026-08-01"})

    assert response.status_code == 422
    erro = response.json()["detail"][0]
    assert erro["loc"] == ["body", "start"]
    assert erro["type"] == "date_from_datetime_parsing"
