from collections.abc import Iterator

import openai
from openai import OpenAI

from .ports import LanguageModel, ModelUnavailable


class GatewayModel(LanguageModel):
    """Fala com o AI Gateway pedindo uma capacidade pelo nome lógico."""

    def __init__(self, base_url: str, api_key: str, capability: str, max_output_tokens: int, timeout: float):
        self._capability = capability
        self._max_output_tokens = max_output_tokens
        # as tentativas extras ficam no gateway; duas camadas multiplicariam as chamadas
        self._client = OpenAI(api_key=api_key, base_url=base_url, max_retries=0, timeout=timeout)

    def complete(self, prompt: str) -> str:
        try:
            response = self._client.chat.completions.create(
                model=self._capability,
                max_tokens=self._max_output_tokens,
                messages=[{"role": "user", "content": prompt}],
            )
        except openai.OpenAIError as error:
            raise ModelUnavailable(str(error)) from error
        return response.choices[0].message.content

    def stream(self, prompt: str) -> Iterator[str]:
        try:
            response = self._client.chat.completions.create(
                model=self._capability,
                max_tokens=self._max_output_tokens,
                messages=[{"role": "user", "content": prompt}],
                stream=True,
            )
            for chunk in response:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        except openai.OpenAIError as error:
            raise ModelUnavailable(str(error)) from error
