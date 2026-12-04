from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# API


class TopicIn(BaseModel):
    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9_-]+$")
    title: str = Field(min_length=1, max_length=200)
    goal: str = Field(min_length=1, max_length=1000)
    opening_question: str = Field(min_length=1, max_length=500)


class GuideIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    intro: str = Field(min_length=1, max_length=2000)
    topics: list[TopicIn] = Field(min_length=1, max_length=20)

    @field_validator("topics")
    @classmethod
    def unique_ids(cls, topics: list[TopicIn]) -> list[TopicIn]:
        ids = [t.id for t in topics]
        if len(ids) != len(set(ids)):
            raise ValueError("topic ids must be unique")
        return topics


class GuideOut(GuideIn):
    model_config = ConfigDict(from_attributes=True)
    id: str
    created_at: datetime


class SessionCreate(BaseModel):
    guide_id: str


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class TurnOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    role: str
    text: str
    topic_id: str | None
    action: str | None
    meta: dict = Field(default_factory=dict)


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    guide_id: str
    status: str
    topic_index: int
    covered: list[str]
    turns: list[TurnOut]
    summary: dict | None


class ReplyOut(BaseModel):
    session_id: str
    status: str
    message: str
    action: str
    topic_id: str | None


# LLM structured output


class InterviewerDecision(BaseModel):
    action: Literal["follow_up", "next_topic", "end"]
    topic_covered: bool = Field(description="True if the current topic's goal is now answered.")
    message: str = Field(min_length=1, max_length=600, description="The next thing to say.")
    reasoning: str = Field(default="", max_length=600)


class TopicFinding(BaseModel):
    topic_id: str
    findings: list[str] = Field(default_factory=list)
    quotes: list[str] = Field(default_factory=list, description="Verbatim participant quotes.")


class InterviewSummary(BaseModel):
    topics: list[TopicFinding]
    overall: str = ""
