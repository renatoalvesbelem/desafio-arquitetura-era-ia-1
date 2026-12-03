import time

ROUTE = "/reports/topics"


def gera_relatorio(api, inicio: str, fim: str) -> dict:
    """202 -> status -> 303 -> resultado, sem seguir redirecionamentos automaticamente."""
    aceito = api.post(ROUTE, json={"start": inicio, "end": fim})
    assert aceito.status_code == 202
    status_url = aceito.headers["Location"]

    limite = time.monotonic() + 120
    while time.monotonic() < limite:
        status = api.get(status_url, follow_redirects=False)
        if status.status_code == 303:
            resultado = api.get(status.headers["Location"], follow_redirects=False)
            assert resultado.status_code == 200
            return resultado.json()
        assert status.status_code == 200
        assert status.json()["state"] in ("pending", "running")
        time.sleep(1)
    raise AssertionError("o relatório não terminou a tempo")


def test_relatorio_de_um_dia(api, snapshot):
    esperado = snapshot("report_2026-08-01")

    corpo = gera_relatorio(api, "2026-08-01", "2026-08-01")

    assert corpo == esperado
    assert corpo["total_tickets"] == sum(t["count"] for t in corpo["topics"])


def test_periodo_sem_tickets(api):
    corpo = gera_relatorio(api, "2025-01-01", "2025-01-31")

    assert corpo == {"start": "2025-01-01", "end": "2025-01-31", "total_tickets": 0, "topics": []}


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


def test_relatorio_desconhecido_e_404(api):
    assert api.get(f"{ROUTE}/status/naoexiste", follow_redirects=False).status_code == 404
    assert api.get(f"{ROUTE}/naoexiste", follow_redirects=False).status_code == 404
