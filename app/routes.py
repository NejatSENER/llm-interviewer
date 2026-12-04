from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.interviewer import Interviewer, SessionClosed
from app.models import Guide, InterviewSession
from app.schemas import GuideIn, GuideOut, MessageIn, ReplyOut, SessionCreate, SessionOut

router = APIRouter()


async def get_db(request: Request):
    async for session in request.app.state.db.session():
        yield session


def get_interviewer(request: Request) -> Interviewer:
    return request.app.state.interviewer


Db = Annotated[AsyncSession, Depends(get_db)]
Agent = Annotated[Interviewer, Depends(get_interviewer)]


async def _load_session(db: AsyncSession, session_id: str) -> InterviewSession:
    session = await db.get(InterviewSession, session_id)
    if session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "session not found")
    return session


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/guides", response_model=GuideOut, status_code=status.HTTP_201_CREATED)
async def create_guide(body: GuideIn, db: Db) -> Guide:
    guide = Guide(title=body.title, intro=body.intro, topics=[t.model_dump() for t in body.topics])
    db.add(guide)
    await db.commit()
    return guide


@router.get("/guides/{guide_id}", response_model=GuideOut)
async def get_guide(guide_id: str, db: Db) -> Guide:
    guide = await db.get(Guide, guide_id)
    if guide is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "guide not found")
    return guide


@router.post("/sessions", response_model=ReplyOut, status_code=status.HTTP_201_CREATED)
async def create_session(body: SessionCreate, db: Db, agent: Agent) -> ReplyOut:
    guide = await db.get(Guide, body.guide_id)
    if guide is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "guide not found")
    session = InterviewSession(guide=guide, covered=[], turns=[])
    db.add(session)
    turn = agent.start(session)
    await db.commit()
    return ReplyOut(
        session_id=session.id,
        status=session.status,
        message=turn.text,
        action="start",
        topic_id=turn.topic_id,
    )


@router.post("/sessions/{session_id}/messages", response_model=ReplyOut)
async def send_message(session_id: str, body: MessageIn, db: Db, agent: Agent) -> ReplyOut:
    session = await _load_session(db, session_id)
    try:
        turn = await agent.reply(session, body.text)
    except SessionClosed:
        raise HTTPException(status.HTTP_409_CONFLICT, "session is already completed") from None
    await db.commit()
    return ReplyOut(
        session_id=session.id,
        status=session.status,
        message=turn.text,
        action=turn.action or "",
        topic_id=turn.topic_id,
    )


@router.get("/sessions/{session_id}", response_model=SessionOut)
async def get_session(session_id: str, db: Db) -> InterviewSession:
    return await _load_session(db, session_id)
