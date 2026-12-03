from openai import OpenAI

from .ports import LanguageModel


class GatewayModel(LanguageModel):
    """Fala com o AI Gateway pedindo uma capacidade pelo nome lógico."""

    def __init__(self, base_url: str, api_key: str, capability: str, max_output_tokens: int):
        self._capability = capability
        self._max_output_tokens = max_output_tokens
        self._client = OpenAI(api_key=api_key, base_url=base_url)

    def complete(self, prompt: str) -> str:
        response = self._client.chat.completions.create(
            model=self._capability,
            max_tokens=self._max_output_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content
