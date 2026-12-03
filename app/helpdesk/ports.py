from datetime import date
from typing import Protocol


class LanguageModel(Protocol):
    """Uma capacidade de linguagem. Quem implementa decide para onde a chamada vai."""

    def complete(self, prompt: str) -> str: ...


class TicketSource(Protocol):
    """De onde vêm os tickets de um período."""

    def in_period(self, start: date, end: date) -> list[dict]: ...
