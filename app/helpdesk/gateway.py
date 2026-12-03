from openai import OpenAI

from . import config


class GatewayModel:
    """Fala com o AI Gateway pedindo uma capacidade pelo nome lógico."""

    def __init__(self, capability: str):
        self._capability = capability
        self._client = OpenAI(api_key=config.GATEWAY_API_KEY, base_url=config.GATEWAY_URL)

    def complete(self, prompt: str) -> str:
        response = self._client.chat.completions.create(
            model=self._capability,
            max_tokens=config.MAX_OUTPUT_TOKENS,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content
