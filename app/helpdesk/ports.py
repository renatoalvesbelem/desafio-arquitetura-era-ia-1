from typing import Protocol


class LanguageModel(Protocol):
    """Uma capacidade de linguagem. Quem implementa decide para onde a chamada vai."""

    def complete(self, prompt: str) -> str: ...
