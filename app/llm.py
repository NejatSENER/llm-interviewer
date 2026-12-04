# Works with anything that speaks the OpenAI chat API (OpenAI, Ollama, vLLM).
# FakeLLM is used for tests and CI so nothing needs a network or an API key.

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Protocol, TypeVar

from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.schemas import InterviewerDecision, InterviewSummary, TopicFinding

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    pass


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    retries: int = 0
    failures: int = 0

    def as_dict(self) -> dict[str, int]:
        return self.__dict__.copy()


class LLMClient(Protocol):
    usage: Usage

    async def generate(self, system: str, context: dict, schema: type[T]) -> T: ...


def _schema_instructions(schema: type[BaseModel]) -> str:
    return (
        "Reply with a single JSON object and nothing else. "
        f"It must validate against this JSON Schema:\n{json.dumps(schema.model_json_schema())}"
    )


def _extract_json(text: str) -> str:
    # small local models sometimes wrap the JSON in prose or code fences
    match = re.search(r"\{.*\}", text, re.DOTALL)
    return match.group(0) if match else text


class OpenAICompatibleLLM:
    def __init__(self, settings: Settings) -> None:
        self.client = AsyncOpenAI(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            timeout=settings.llm_timeout_seconds,
        )
        self.model = settings.llm_model
        self.max_retries = settings.llm_max_retries
        self.usage = Usage()

    async def generate(self, system: str, context: dict, schema: type[T]) -> T:
        messages = [
            {"role": "system", "content": f"{system}\n\n{_schema_instructions(schema)}"},
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ]
        last_error = ""
        for attempt in range(self.max_retries + 1):
            if attempt:
                self.usage.retries += 1
                messages.append(
                    {
                        "role": "user",
                        "content": f"Your last reply was invalid: {last_error}. Return valid JSON.",
                    }
                )
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                response_format={"type": "json_object"},
                temperature=0.3,
            )
            self.usage.calls += 1
            if response.usage:
                self.usage.prompt_tokens += response.usage.prompt_tokens
                self.usage.completion_tokens += response.usage.completion_tokens
            content = response.choices[0].message.content or ""
            try:
                return schema.model_validate_json(_extract_json(content))
            except ValidationError as exc:
                last_error = exc.errors(include_url=False)[0]["msg"]
                messages.append({"role": "assistant", "content": content})
                log.warning("invalid %s from model: %s", schema.__name__, last_error)
        self.usage.failures += 1
        raise LLMError(f"model did not return a valid {schema.__name__}: {last_error}")


@dataclass
class FakeLLM:
    min_words: int = 8
    usage: Usage = field(default_factory=Usage)

    async def generate(self, system: str, context: dict, schema: type[T]) -> T:
        self.usage.calls += 1
        if schema is InterviewerDecision:
            return self._decide(context)  # type: ignore[return-value]
        if schema is InterviewSummary:
            return self._summarize(context)  # type: ignore[return-value]
        if hasattr(schema, "fake"):  # eval schemas bring their own offline answer
            return schema.fake(context)  # type: ignore[attr-defined]
        raise LLMError(f"FakeLLM cannot produce {schema.__name__}")

    def _decide(self, ctx: dict) -> InterviewerDecision:
        answer = ctx["last_participant_message"]
        topic = ctx["current_topic"]
        if (
            len(answer.split()) < self.min_words
            and ctx["follow_ups_so_far"] < ctx["max_follow_ups"]
        ):
            return InterviewerDecision(
                action="follow_up",
                topic_covered=False,
                message=f"Could you tell me a bit more about that? ({topic['title']})",
            )
        next_topic = ctx.get("next_topic")
        if next_topic is None:
            return InterviewerDecision(
                action="end",
                topic_covered=True,
                message="Thank you, that's everything I wanted to ask.",
            )
        return InterviewerDecision(
            action="next_topic",
            topic_covered=True,
            message=f"Thank you. {next_topic['opening_question']}",
        )

    def _summarize(self, ctx: dict) -> InterviewSummary:
        findings = []
        for topic in ctx["topics"]:
            answers = [
                t["text"]
                for t in ctx["transcript"]
                if t["role"] == "participant" and t["topic_id"] == topic["id"]
            ]
            quotes = [a.split(".")[0].strip() for a in answers if a.strip()]
            findings.append(
                TopicFinding(topic_id=topic["id"], findings=quotes[:2], quotes=quotes[:2])
            )
        return InterviewSummary(topics=findings, overall=f"{len(findings)} topics discussed.")


def build_llm(settings: Settings) -> LLMClient:
    if settings.llm_provider == "openai":
        return OpenAICompatibleLLM(settings)
    return FakeLLM()
