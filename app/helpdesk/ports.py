from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from typing import Protocol


class ModelUnavailable(Exception):
    """Nenhum destino respondeu: timeout, fallbacks esgotados ou recusa por orçamento/limite."""


class LanguageModel(Protocol):
    """Uma capacidade de linguagem. Quem implementa decide para onde a chamada vai."""

    def complete(self, prompt: str) -> str: ...

    def stream(self, prompt: str) -> Iterator[str]: ...


class TicketSource(Protocol):
    """De onde vêm os tickets de um período."""

    def in_period(self, start: date, end: date) -> list[dict]: ...


@dataclass
class ReportJob:
    state: str  # "pending" | "running" | "done" | "failed"
    done: int = 0
    total: int = 0
    reason: str | None = None
    result: object | None = None


class ReportJobs(Protocol):
    """Onde ficam os trabalhos de relatório e o andamento de cada um."""

    def create(self) -> str: ...

    def get(self, job_id: str) -> ReportJob | None: ...

    def progress(self, job_id: str, done: int, total: int) -> None: ...

    def finish(self, job_id: str, result: object) -> None: ...

    def fail(self, job_id: str, reason: str) -> None: ...
