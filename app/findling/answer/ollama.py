"""Answers from a chat model on an Ollama server, streamed as they are generated."""

import json
from collections.abc import Iterator, Sequence

import httpx
from pydantic import BaseModel, ConfigDict, Field

from findling.answer.base import SYSTEM_PROMPT, Passage, user_prompt


class OllamaAnswerer:
    class Config(BaseModel):
        model_config = ConfigDict(extra="forbid")

        url: str = "http://localhost:11434"
        model: str = Field("qwen3:4b", description="Any chat model pulled into Ollama.")
        timeout: float = Field(300.0, gt=0)
        think: bool = Field(False, description="Let reasoning models think first (slower).")

    def __init__(self, config: Config, *, transport: httpx.BaseTransport | None = None) -> None:
        self.config = config
        self._client = httpx.Client(
            base_url=config.url, timeout=config.timeout, transport=transport
        )

    def answer(self, question: str, passages: Sequence[Passage]) -> Iterator[str]:
        body = {
            "model": self.config.model,
            "stream": True,
            "think": self.config.think,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt(question, passages)},
            ],
        }
        with self._client.stream("POST", "/api/chat", json=body) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                if text := chunk.get("message", {}).get("content"):
                    yield text
                if chunk.get("done"):
                    return
