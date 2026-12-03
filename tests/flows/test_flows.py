import json
import time

import pytest

TEXT = "Meu pedido #481516 não chegou e já passou do prazo, urgente"
TICKET = {"ticket_id": "TK-00042", "text": TEXT}


def classify(api):
    return api.post("/tickets/classification", json=TICKET)


def stream_suggestion(api):
    """Devolve (status, [(evento, dados, instante)], início)."""
    eventos = []
    inicio = time.monotonic()
    with api.stream("POST", "/tickets/reply-suggestion", json=TICKET) as response:
        buffer = ""
        for pedaco in response.iter_text():
            buffer += pedaco
            while "\n\n" in buffer:
                bloco, buffer = buffer.split("\n\n", 1)
                evento, dados = "message", None
                for linha in bloco.split("\n"):
                    if linha.startswith("event: "):
                        evento = linha[len("event: "):]
                    elif linha.startswith("data: "):
                        dados = json.loads(linha[len("data: "):])
                eventos.append((evento, dados, time.monotonic() - inicio))
        status = response.status_code
    return status, eventos


def start_report(api, start, end):
    started = time.monotonic()
    response = api.post("/reports/topics", json={"start": start, "end": end})
    return response, time.monotonic() - started


def poll(api, location, timeout):
    """Devolve (estado final, corpo do status ou do resultado)."""
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        status = api.get(location, follow_redirects=False)
        assert status.status_code != 504
        if status.status_code == 303:
            result = api.get(status.headers["Location"], follow_redirects=False)
            assert result.status_code == 200
            return "done", result.json()
        body = status.json()
        if body["state"] == "failed":
            return "failed", body
        time.sleep(1)
    raise AssertionError("o job não terminou a tempo")


def test_f1_responde_rapido(api):
    started = time.monotonic()
    response = classify(api)

    assert response.status_code == 200
    assert time.monotonic() - started <= 3


def test_f2_primeiro_trecho_chega_cedo(api):
    status, eventos = stream_suggestion(api)

    assert status == 200
    chunks = [instante for evento, _, instante in eventos if evento == "message"]
    total = eventos[-1][2]
    assert eventos[-1][0] == "end"
    assert chunks[0] <= 1.5
    assert chunks[0] < total / 2


@pytest.mark.slow
def test_f3_relatorio_do_mes(api, calls):
    response, elapsed = start_report(api, "2026-08-01", "2026-08-31")

    assert response.status_code == 202
    assert elapsed <= 1
    assert response.headers["Location"].startswith("/reports/topics/status/")
    assert response.headers["Retry-After"]

    state, body = poll(api, response.headers["Location"], 240)

    assert state == "done"
    assert body["total_tickets"] == 5000
    topics = calls("topics")
    assert len(topics) == 34
    assert all(c["status"] == 200 for c in topics)


def test_f3_falha_quando_os_dois_providers_caem(api, fail):
    fail("error_500", "openai")
    fail("error_500", "anthropic")

    response, _ = start_report(api, "2026-08-01", "2026-08-01")
    assert response.status_code == 202
    state, body = poll(api, response.headers["Location"], 60)

    assert state == "failed"
    assert body["reason"]


def test_f1_com_primario_em_timeout_usa_o_outro_provider(api, fail, calls):
    fail("timeout", "openai")

    started = time.monotonic()
    response = classify(api)

    assert response.status_code == 200
    assert time.monotonic() - started <= 15
    assert any(c["provider"] == "anthropic" and c["task"] == "classify" and c["status"] == 200 for c in calls())


def test_f2_falha_no_meio_do_stream(api, fail):
    fail("midstream_error", "anthropic")

    status, eventos = stream_suggestion(api)

    assert status == 200
    assert any(evento == "message" for evento, _, _ in eventos)
    evento, dados, _ = eventos[-1]
    assert evento == "error"
    assert dados["ticket_id"] == "TK-00042"
    assert dados["message"]


def test_f1_com_um_modelo_em_erro_cai_no_equivalente(api, fail, calls):
    fail("error_500", "openai", "gpt-fake-large")

    response = classify(api)

    assert response.status_code == 200
    sequence = [(c["model"], c["status"]) for c in calls("classify")]
    assert sequence == [("gpt-fake-large", 500), ("gpt-fake-large", 500), ("claude-fake-large", 200)]


def test_com_os_dois_large_em_erro_so_o_mini_responde(api, fail, calls):
    fail("error_500", "openai", "gpt-fake-large")
    fail("error_500", "anthropic", "claude-fake-large")

    assert classify(api).status_code == 200
    assert any(c["model"] == "gpt-fake-mini" and c["status"] == 200 for c in calls("classify"))

    status, eventos = stream_suggestion(api)
    assert status == 200
    assert eventos[-1][0] == "end"

    before = len(calls())
    extraction = api.post("/tickets/extraction", json=TICKET)
    assert extraction.status_code == 503
    assert extraction.json()["detail"]
    assert not any("mini" in c["model"] for c in calls("extract"))
    assert len(calls()) > before

    response, _ = start_report(api, "2026-08-01", "2026-08-01")
    assert response.status_code == 202
    state, _ = poll(api, response.headers["Location"], 90)
    assert state == "done"
