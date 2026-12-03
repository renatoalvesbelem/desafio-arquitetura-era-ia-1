from collections.abc import Iterator

from .ports import LanguageModel
from .schemas import TicketInput


class ReplySuggester:
    def __init__(self, model: LanguageModel):
        self._model = model

    def stream(self, ticket: TicketInput) -> Iterator[str]:
        return self._model.stream(f"TASK: suggest\n{ticket.text}")
