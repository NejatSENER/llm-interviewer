import logging
from dataclasses import dataclass

from app.config import Settings
from app.llm import LLMClient, LLMError
from app.models import Guide, InterviewSession, Turn
from app.prompts import INTERVIEWER_SYSTEM, SUMMARY_SYSTEM
from app.redaction import redact
from app.schemas import InterviewerDecision, InterviewSummary

log = logging.getLogger(__name__)

GOODBYE = "Thank you so much for your time, that's everything I wanted to ask."
ASK_MORE = "Could you tell me a little more about that?"
HISTORY_WINDOW = 12


class SessionClosed(Exception):
    pass


@dataclass
class NextStep:
    action: str
    message: str
    source: str  # model, guardrail or fallback
    reason: str = ""


def opening_message(guide: Guide) -> str:
    return f"{guide.intro}\n\n{guide.topics[0]['opening_question']}"


def _normalize(text: str) -> str:
    return " ".join(text.lower().strip(" \"'.").split())


def ground_quotes(summary: InterviewSummary, turns: list[Turn]) -> list[str]:
    """Quotes that the participant never actually said."""
    spoken = _normalize(" ".join(t.text for t in turns if t.role == "participant"))
    quotes = [q for topic in summary.topics for q in topic.quotes]
    return [q for q in quotes if _normalize(q) and _normalize(q) not in spoken]


class Interviewer:
    def __init__(self, llm: LLMClient, settings: Settings) -> None:
        self.llm = llm
        self.settings = settings

    def start(self, session: InterviewSession) -> Turn:
        first_topic = session.guide.topics[0]["id"]
        turn = self._append_turn(
            session, "interviewer", opening_message(session.guide), first_topic
        )
        turn.action = "start"
        turn.meta = {"source": "template"}
        return turn

    async def reply(self, session: InterviewSession, text: str) -> Turn:
        if session.status != "active":
            raise SessionClosed(session.id)

        topics = session.guide.topics
        current = topics[session.topic_index]["id"]

        clean_text, redactions = redact(text)
        answer = self._append_turn(session, "participant", clean_text, current)
        answer.meta = {"redactions": redactions}

        step = await self._ask_model(session, clean_text)
        step = self._enforce_rules(session, step)

        if step.action == "follow_up":
            session.follow_ups += 1
        elif step.action == "next_topic":
            self._mark_covered(session, current)
            session.topic_index += 1
            session.follow_ups = 0
        elif step.action == "end":
            self._mark_covered(session, current)
            session.status = "completed"

        topic_now = topics[session.topic_index]["id"]
        turn = self._append_turn(session, "interviewer", step.message, topic_now)
        turn.action = step.action
        turn.meta = {"source": step.source, "reason": step.reason}

        if session.status == "completed":
            session.summary = await self.summarize(session)
        return turn

    async def summarize(self, session: InterviewSession) -> dict:
        context = {
            "topics": session.guide.topics,
            "transcript": [
                {"role": t.role, "text": t.text, "topic_id": t.topic_id} for t in session.turns
            ],
        }
        try:
            summary = await self.llm.generate(SUMMARY_SYSTEM, context, InterviewSummary)
        except LLMError as exc:
            log.error("summary failed for %s: %s", session.id, exc)
            return {"error": str(exc)}

        result = summary.model_dump()
        result["ungrounded_quotes"] = ground_quotes(summary, session.turns)
        return result

    async def _ask_model(self, session: InterviewSession, answer: str) -> NextStep:
        topics = session.guide.topics
        idx = session.topic_index
        context = {
            "guide_title": session.guide.title,
            "current_topic": topics[idx],
            "next_topic": topics[idx + 1] if idx + 1 < len(topics) else None,
            "remaining_topics": len(topics) - idx - 1,
            "follow_ups_so_far": session.follow_ups,
            "max_follow_ups": self.settings.max_follow_ups_per_topic,
            "transcript": [
                {"role": t.role, "text": t.text} for t in session.turns[-HISTORY_WINDOW:]
            ],
            "last_participant_message": answer,
        }
        try:
            decision = await self.llm.generate(INTERVIEWER_SYSTEM, context, InterviewerDecision)
        except Exception as exc:
            # timeouts, connection errors and bad output all end up here
            log.warning("model failed for session %s, using fallback: %s", session.id, exc)
            if session.follow_ups < self.settings.max_follow_ups_per_topic:
                return NextStep("follow_up", ASK_MORE, "fallback", "model unavailable")
            return NextStep("next_topic", "", "fallback", "model unavailable")

        return NextStep(decision.action, decision.message.strip(), "model", decision.reasoning)

    def _enforce_rules(self, session: InterviewSession, step: NextStep) -> NextStep:
        topics = session.guide.topics
        on_last_topic = session.topic_index == len(topics) - 1
        questions_asked = sum(1 for t in session.turns if t.role == "interviewer")

        if questions_asked >= self.settings.max_turns:
            return NextStep("end", GOODBYE, "guardrail", "max turns reached")

        if (
            step.action == "follow_up"
            and session.follow_ups >= self.settings.max_follow_ups_per_topic
        ):
            step = NextStep("next_topic", "", "guardrail", "follow-up limit reached")

        if step.action == "end" and not on_last_topic:
            step = NextStep("next_topic", "", "guardrail", "model tried to end early")

        if step.action == "next_topic" and on_last_topic:
            return NextStep("end", GOODBYE, step.source, step.reason or "last topic finished")

        if step.action == "end" and not step.message:
            step.message = GOODBYE

        # our own transitions don't come with a message, so ask the next opening question
        if step.action == "next_topic" and (step.source != "model" or not step.message):
            next_question = topics[session.topic_index + 1]["opening_question"]
            step.message = f"Thank you. {next_question}"

        return step

    @staticmethod
    def _mark_covered(session: InterviewSession, topic_id: str) -> None:
        if topic_id not in session.covered:
            # reassign so SQLAlchemy notices the change to the JSON column
            session.covered = [*session.covered, topic_id]

    @staticmethod
    def _append_turn(session: InterviewSession, role: str, text: str, topic_id: str) -> Turn:
        turn = Turn(role=role, text=text, topic_id=topic_id, position=len(session.turns), meta={})
        session.turns.append(turn)
        return turn
