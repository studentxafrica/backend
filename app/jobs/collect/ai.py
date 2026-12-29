"""
The AI services the advert check can use, behind one interface.

Each provider takes the same instructions, advert text and answer shape, and
hands back the same Answer, so app/jobs/collect/check.py doesn't depend on
any one service. Which models are used, and in what order, is a setting
(JOBS_AI_MODELS); adding a service means adding a provider here and its
models to MODELS.

Both services run batches at half price: Anthropic's Message Batches and
OpenAI's Batch API (with the Responses API).
"""
from __future__ import annotations

import copy
import io
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable, Literal

import anthropic
import openai
from anthropic.types.messages.batch_create_params import Request
from flask import current_app

# Model -> (provider, US dollars per million input tokens, per million output tokens) at standard prices.
MODELS = {
    "claude-haiku-5-5": ("anthropic", Decimal("0.10"), Decimal("0.50")),
    "claude-sonnet-5-5": ("anthropic", Decimal("2.00"), Decimal("10.00")),
    "claude-opus-5-5": ("anthropic", Decimal("4.00"), Decimal("20.00")),
    "gpt-6-luna": ("openai", Decimal("0.10"), Decimal("0.50")),
}
BATCH_DISCOUNT = Decimal("0.5")


@dataclass
class Answer:
    """What came back for one advert.

    kind is "answer" (text to read), "unusable" (refused, cut short, or the
    request itself was rejected: counts as a failed try), or "retry" (the
    service had a problem: try again without counting it).
    """
    custom_id: str
    kind: Literal["answer", "unusable", "retry"]
    text: str | None = None
    problem: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Prompt:
    system: str
    schema: dict
    max_tokens: int
    effort: str


@dataclass
class Progress:
    """Where a batch has got to: finished (one way or another), and how many of its adverts are answered."""
    ended: bool
    answered: int


class ServiceError(Exception):
    """The service couldn't be reached or refused the request; another model may be tried."""


def provider_of(model: str) -> str:
    return MODELS[model][0]


def configured_models() -> list[str]:
    """JOBS_AI_MODELS, in order of preference. A model without prices in MODELS is a mistake in the settings."""
    models = [m.strip() for m in (current_app.config.get("JOBS_AI_MODELS") or "").split(",") if m.strip()]
    unknown = [m for m in models if m not in MODELS]
    if unknown:
        raise ValueError(f"JOBS_AI_MODELS names {', '.join(unknown)}, which has no prices in "
                         f"app/jobs/collect/ai.py MODELS; add them there first.")
    return models


def usable_models() -> list[str]:
    """The configured models whose service has an API key."""
    return [m for m in configured_models() if current_app.config.get(PROVIDERS[provider_of(m)].key_setting)]


def cost(model: str, input_tokens: int, output_tokens: int, batch: bool) -> Decimal:
    _, price_in, price_out = MODELS[model]
    amount = (input_tokens * price_in + output_tokens * price_out) / Decimal(1_000_000)
    return amount * BATCH_DISCOUNT if batch else amount


# Anthropic -----------------------------------------------------------------

class AnthropicProvider:
    name = "anthropic"
    key_setting = "ANTHROPIC_API_KEY"

    def __init__(self, client=None):
        self._client = client

    @property
    def client(self):
        if self._client is None:
            self._client = anthropic.Anthropic(
                api_key=current_app.config[self.key_setting], max_retries=3, timeout=120)
        return self._client

    def params(self, model: str, prompt: Prompt, text: str) -> dict:
        return {
            "model": model,
            "max_tokens": prompt.max_tokens,
            "system": prompt.system,
            "output_config": {"effort": prompt.effort,
                              "format": {"type": "json_schema", "schema": anthropic.transform_schema(prompt.schema)}},
            "messages": [{"role": "user", "content": text}],
        }

    def submit(self, model: str, prompt: Prompt, adverts: list[tuple[str, str]]) -> str:
        requests = [Request(custom_id=custom_id, params=self.params(model, prompt, text)) for custom_id, text in adverts]
        try:
            return self.client.messages.batches.create(requests=requests).id
        except anthropic.APIError as error:
            raise ServiceError(type(error).__name__) from error

    def progress(self, batch_id: str, size: int) -> Progress:
        try:
            batch = self.client.messages.batches.retrieve(batch_id)
        except anthropic.APIError as error:
            raise ServiceError(type(error).__name__) from error
        # Only the count still processing moves before the whole batch ends.
        return Progress(ended=batch.processing_status == "ended",
                        answered=max(0, size - batch.request_counts.processing))

    def results(self, batch_id: str) -> Iterable[Answer]:
        try:
            results = list(self.client.messages.batches.results(batch_id))
        except anthropic.APIError as error:
            raise ServiceError(type(error).__name__) from error
        for result in results:
            outcome = result.result
            if outcome.type == "succeeded":
                yield self._read(result.custom_id, outcome.message)
            elif outcome.type == "errored" and outcome.error.error.type == "invalid_request_error":
                yield Answer(result.custom_id, "unusable", problem=outcome.error.error.message)
            else:
                yield Answer(result.custom_id, "retry", problem=outcome.type)

    def ask(self, model: str, prompt: Prompt, text: str) -> Answer:
        try:
            message = self.client.messages.create(**self.params(model, prompt, text))
        except anthropic.APIError as error:
            raise ServiceError(f"{type(error).__name__}: {error}") from error
        return self._read("", message)

    @staticmethod
    def _read(custom_id: str, message) -> Answer:
        tokens = {"input_tokens": message.usage.input_tokens or 0, "output_tokens": message.usage.output_tokens or 0}
        if message.stop_reason == "refusal":
            return Answer(custom_id, "unusable", problem="The model declined to assess the advert", **tokens)
        if message.stop_reason == "max_tokens":
            return Answer(custom_id, "unusable", problem="The answer was cut short", **tokens)
        text = next((block.text for block in message.content if block.type == "text"), None)
        return Answer(custom_id, "answer", text=text, **tokens)


# OpenAI --------------------------------------------------------------------

def _without_formats(schema):
    """The schema without string formats, which strict mode may not accept; the answer is validated here anyway."""
    if isinstance(schema, dict):
        return {key: _without_formats(value) for key, value in schema.items() if key != "format"}
    if isinstance(schema, list):
        return [_without_formats(item) for item in schema]
    return schema


class OpenAIProvider:
    name = "openai"
    key_setting = "OPENAI_API_KEY"
    # Finished, one way or another; results may be partial.
    ENDED = {"completed", "failed", "expired", "cancelled"}

    def __init__(self, client=None):
        self._client = client

    @property
    def client(self):
        if self._client is None:
            self._client = openai.OpenAI(api_key=current_app.config[self.key_setting], max_retries=3, timeout=120)
        return self._client

    def body(self, model: str, prompt: Prompt, text: str) -> dict:
        return {
            "model": model,
            "instructions": prompt.system,
            "input": text,
            "max_output_tokens": prompt.max_tokens,
            "reasoning": {"effort": prompt.effort},
            "text": {"format": {"type": "json_schema", "name": "advert_reading", "strict": True,
                                "schema": _without_formats(copy.deepcopy(prompt.schema))}},
            "store": False,
        }

    def submit(self, model: str, prompt: Prompt, adverts: list[tuple[str, str]]) -> str:
        lines = [json.dumps({"custom_id": custom_id, "method": "POST", "url": "/v1/responses",
                             "body": self.body(model, prompt, text)}) for custom_id, text in adverts]
        try:
            upload = self.client.files.create(file=("adverts.jsonl", io.BytesIO("\n".join(lines).encode())),
                                              purpose="batch")
            return self.client.batches.create(input_file_id=upload.id, endpoint="/v1/responses",
                                              completion_window="24h").id
        except openai.APIError as error:
            raise ServiceError(type(error).__name__) from error

    def progress(self, batch_id: str, size: int) -> Progress:
        try:
            batch = self.client.batches.retrieve(batch_id)
        except openai.APIError as error:
            raise ServiceError(type(error).__name__) from error
        counts = batch.request_counts  # missing while the batch is still being validated
        return Progress(ended=batch.status in self.ENDED,
                        answered=(counts.completed + counts.failed) if counts else 0)

    def results(self, batch_id: str) -> Iterable[Answer]:
        try:
            batch = self.client.batches.retrieve(batch_id)
            lines = []
            for file_id in (batch.output_file_id, batch.error_file_id):
                if file_id:
                    lines += self.client.files.content(file_id).text.splitlines()
        except openai.APIError as error:
            raise ServiceError(type(error).__name__) from error
        # A batch rejected as a whole has no lines; the caller counts adverts without one as failed tries.
        for line in lines:
            if line.strip():
                yield self._read_line(json.loads(line))

    def ask(self, model: str, prompt: Prompt, text: str) -> Answer:
        try:
            response = self.client.responses.create(**self.body(model, prompt, text))
        except openai.APIError as error:
            raise ServiceError(f"{type(error).__name__}: {error}") from error
        return self._read_response("", response.model_dump())

    def _read_line(self, line: dict) -> Answer:
        custom_id, response, error = line.get("custom_id", ""), line.get("response"), line.get("error")
        if response and response.get("status_code") == 200:
            return self._read_response(custom_id, response.get("body") or {})
        status = (response or {}).get("status_code")
        message = ((response or {}).get("body") or {}).get("error", {}).get("message") or (error or {}).get("message")
        if status and 400 <= status < 500 and status not in (408, 409, 429):
            return Answer(custom_id, "unusable", problem=message or f"Rejected ({status})")
        return Answer(custom_id, "retry", problem=message or (error or {}).get("code") or f"Failed ({status})")

    @staticmethod
    def _read_response(custom_id: str, body: dict) -> Answer:
        usage = body.get("usage") or {}
        tokens = {"input_tokens": usage.get("input_tokens") or 0, "output_tokens": usage.get("output_tokens") or 0}
        if body.get("status") == "incomplete":
            reason = (body.get("incomplete_details") or {}).get("reason")
            problem = "The answer was cut short" if reason == "max_output_tokens" else f"The answer was incomplete ({reason})"
            return Answer(custom_id, "unusable", problem=problem, **tokens)
        for item in body.get("output") or []:
            if item.get("type") != "message":
                continue
            for part in item.get("content") or []:
                if part.get("type") == "refusal":
                    return Answer(custom_id, "unusable", problem="The model declined to assess the advert", **tokens)
                if part.get("type") == "output_text":
                    return Answer(custom_id, "answer", text=part.get("text"), **tokens)
        return Answer(custom_id, "answer", text=None, **tokens)


PROVIDERS = {"anthropic": AnthropicProvider, "openai": OpenAIProvider}
