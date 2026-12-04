from dataclasses import dataclass, field

import pytest

from app.config import Settings
from app.interviewer import Interviewer, SessionClosed, ground_quotes
from app.llm import LLMError, Usage
from app.models import Guide, InterviewSession, Turn
from app.schemas import InterviewerDecision, InterviewSummary, TopicFinding
from tests.conftest import GUIDE

LONG = "I keep the box next to the coffee machine so I see it every single morning."


@dataclass
class ScriptedLLM:
    # hands out queued decisions in order, raises if the queued item is an exception
    decisions: list = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)

    async def generate(self, system, context, schema):
        if schema is InterviewSummary:
            return InterviewSummary(topics=[])
        item = self.decisions.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make_session() -> InterviewSession:
    guide = Guide(title=GUIDE["title"], intro=GUIDE["intro"], topics=GUIDE["topics"])
    return InterviewSession(
        guide=guide, status="active", topic_index=0, follow_ups=0, covered=[], turns=[]
    )


def make(llm, **overrides) -> tuple[Interviewer, InterviewSession]:
    settings = Settings(llm_provider="fake", **overrides)
    agent = Interviewer(llm, settings)
    session = make_session()
    agent.start(session)
    return agent, session


def decision(action, message="Next question?", covered=False):
    return InterviewerDecision(action=action, topic_covered=covered, message=message)


async def test_follow_up_stays_on_topic():
    agent, session = make(ScriptedLLM([decision("follow_up", "What happens on weekends?")]))
    turn = await agent.reply(session, "Mornings.")
    assert turn.action == "follow_up"
    assert session.topic_index == 0
    assert session.follow_ups == 1


async def test_follow_up_limit_forces_next_topic():
    llm = ScriptedLLM([decision("follow_up")] * 3)
    agent, session = make(llm, max_follow_ups_per_topic=2)
    await agent.reply(session, "a")
    await agent.reply(session, "b")
    turn = await agent.reply(session, "c")
    assert turn.action == "next_topic"
    assert turn.meta["source"] == "guardrail"
    assert session.covered == ["routine"]
    assert GUIDE["topics"][1]["opening_question"] in turn.text


async def test_model_cannot_end_before_last_topic():
    agent, session = make(ScriptedLLM([decision("end", "Bye!")]))
    turn = await agent.reply(session, LONG)
    assert turn.action == "next_topic"
    assert session.status == "active"
    assert turn.meta["reason"] == "model tried to end early"


async def test_next_topic_on_last_topic_ends_and_summarises():
    llm = ScriptedLLM([decision("next_topic", covered=True), decision("next_topic", covered=True)])
    agent, session = make(llm)
    await agent.reply(session, LONG)
    turn = await agent.reply(session, LONG)
    assert turn.action == "end"
    assert session.status == "completed"
    assert session.covered == ["routine", "barriers"]
    assert session.summary is not None


async def test_model_failure_falls_back_without_breaking_the_interview():
    agent, session = make(ScriptedLLM([LLMError("bad json"), TimeoutError()]))
    first = await agent.reply(session, "hmm")
    second = await agent.reply(session, "ok")
    assert first.meta["source"] == second.meta["source"] == "fallback"
    assert first.action == second.action == "follow_up"


async def test_participant_text_is_redacted_before_storage_and_model():
    seen = {}

    class SpyLLM(ScriptedLLM):
        async def generate(self, system, context, schema):
            seen.update(context)
            return await super().generate(system, context, schema)

    agent, session = make(SpyLLM([decision("follow_up")]))
    await agent.reply(session, "Reach me on 0532 123 45 67 any time.")
    stored = session.turns[1]
    assert "0532" not in stored.text and "[PHONE]" in stored.text
    assert "0532" not in seen["last_participant_message"]
    assert stored.meta["redactions"] == {"PHONE": 1}


async def test_completed_session_rejects_messages():
    agent, session = make(ScriptedLLM())
    session.status = "completed"
    with pytest.raises(SessionClosed):
        await agent.reply(session, "hello")


def test_ground_quotes_flags_invented_quotes():
    transcript = [Turn(role="participant", text="I usually forget on Sundays.", position=1)]
    summary = InterviewSummary(
        topics=[
            TopicFinding(
                topic_id="routine", quotes=["I usually forget on Sundays", "I never miss a dose"]
            )
        ]
    )
    assert ground_quotes(summary, transcript) == ["I never miss a dose"]
