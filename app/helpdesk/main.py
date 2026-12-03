import json
import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from itertools import chain

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .classification import TicketClassifier
from .extraction import OrderExtractor
from .gateway import GatewayModel
from .jobs import InMemoryReportJobs
from .ports import ModelUnavailable
from .report import TopicsReporter
from .schemas import Classification, OrderData, PeriodInput, TicketInput, TopicsReport
from .suggestion import ReplySuggester
from .tickets import TicketFile

GATEWAY_URL = os.environ["GATEWAY_URL"]
GATEWAY_API_KEY = os.environ["GATEWAY_API_KEY"]

MAX_OUTPUT_TOKENS = 2000

CLASSIFICATION_TIMEOUT = 12.0
SUGGESTION_TIMEOUT = 30.0
EXTRACTION_TIMEOUT = 12.0
REPORT_BATCH_TIMEOUT = 40.0

TICKETS_FILE = "/data/tickets.jsonl"
TICKETS_PER_CALL = 150

RETRY_AFTER_SECONDS = 5


def gateway(capability: str, timeout: float) -> GatewayModel:
    return GatewayModel(GATEWAY_URL, GATEWAY_API_KEY, capability, MAX_OUTPUT_TOKENS, timeout)


app = FastAPI(title="Helpdesk")

jobs = InMemoryReportJobs()
report_worker = ThreadPoolExecutor(max_workers=2)

classifier = TicketClassifier(gateway("ticket-classification", CLASSIFICATION_TIMEOUT))
suggester = ReplySuggester(gateway("reply-suggestion", SUGGESTION_TIMEOUT))
extractor = OrderExtractor(gateway("order-extraction", EXTRACTION_TIMEOUT))
reporter = TopicsReporter(gateway("topics-report", REPORT_BATCH_TIMEOUT), TicketFile(TICKETS_FILE), jobs,
                          TICKETS_PER_CALL)


@app.exception_handler(ModelUnavailable)
def model_unavailable(request: Request, error: ModelUnavailable) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "O serviço de IA está indisponível no momento; tente novamente"})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classifier.classify(ticket)


def sse(data: dict, event: str | None = None) -> str:
    prefix = f"event: {event}\n" if event else ""
    return f"{prefix}data: {json.dumps(data, ensure_ascii=False)}\n\n"


def suggestion_events(ticket_id: str, chunks: Iterator[str]) -> Iterator[str]:
    try:
        for chunk in chunks:
            yield sse({"chunk": chunk})
    except Exception:
        yield sse({"ticket_id": ticket_id, "message": "A geração foi interrompida"}, event="error")
        return
    yield sse({"ticket_id": ticket_id}, event="end")


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> StreamingResponse:
    chunks = suggester.stream(ticket)
    # O primeiro trecho sai antes da resposta: sem destino, o cliente recebe 503 e não um 200 com erro.
    first = next(chunks, None)
    started = chunks if first is None else chain([first], chunks)
    return StreamingResponse(suggestion_events(ticket.ticket_id, started), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return extractor.extract(ticket)


@app.post("/reports/topics", status_code=202)
def start_topics_report(period: PeriodInput, response: Response) -> dict:
    reporter.check(period)
    job_id = jobs.create()
    report_worker.submit(reporter.run, job_id, period)
    response.headers["Location"] = f"/reports/topics/status/{job_id}"
    response.headers["Retry-After"] = str(RETRY_AFTER_SECONDS)
    return {"job_id": job_id, "state": "pending"}


@app.get("/reports/topics/status/{job_id}")
def topics_report_status(job_id: str):
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Relatório não encontrado")
    if job.state == "done":
        return Response(status_code=303, headers={"Location": f"/reports/topics/{job_id}"})
    if job.state == "failed":
        return {"state": "failed", "reason": job.reason}
    if job.state == "running":
        return {"state": "running", "progress": f"{job.done}/{job.total}"}
    return {"state": "pending"}


@app.get("/reports/topics/{job_id}")
def topics_report(job_id: str) -> TopicsReport:
    job = jobs.get(job_id)
    if job is None or job.state != "done":
        raise HTTPException(status_code=404, detail="Relatório não encontrado")
    return job.result
