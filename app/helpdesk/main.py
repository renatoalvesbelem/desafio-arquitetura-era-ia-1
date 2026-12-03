import os

from fastapi import FastAPI

from .classification import TicketClassifier
from .extraction import OrderExtractor
from .gateway import GatewayModel
from .report import TopicsReporter
from .schemas import (Classification, OrderData, PeriodInput, ReplySuggestion, TicketInput,
                      TopicsReport)
from .suggestion import ReplySuggester
from .tickets import TicketFile

GATEWAY_URL = os.environ["GATEWAY_URL"]
GATEWAY_API_KEY = os.environ["GATEWAY_API_KEY"]

MAX_OUTPUT_TOKENS = 2000

TICKETS_FILE = "/data/tickets.jsonl"
TICKETS_PER_CALL = 150


def gateway(capability: str) -> GatewayModel:
    return GatewayModel(GATEWAY_URL, GATEWAY_API_KEY, capability, MAX_OUTPUT_TOKENS)


app = FastAPI(title="Helpdesk")

classifier = TicketClassifier(gateway("ticket-classification"))
suggester = ReplySuggester(gateway("reply-suggestion"))
extractor = OrderExtractor(gateway("order-extraction"))
reporter = TopicsReporter(gateway("topics-report"), TicketFile(TICKETS_FILE), TICKETS_PER_CALL)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classifier.classify(ticket)


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> ReplySuggestion:
    return suggester.suggest(ticket)


@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return extractor.extract(ticket)


@app.post("/reports/topics")
def topics_report(period: PeriodInput) -> TopicsReport:
    return reporter.topics(period)
