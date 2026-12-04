import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import Settings, get_settings
from app.db import Database
from app.interviewer import Interviewer
from app.llm import LLMClient, build_llm
from app.routes import router


def create_app(settings: Settings | None = None, llm: LLMClient | None = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.database_url)
        await db.create_all()
        app.state.db = db
        app.state.interviewer = Interviewer(llm or build_llm(settings), settings)
        yield
        await db.dispose()

    app = FastAPI(title="LLM Interviewer", version="0.1.0", lifespan=lifespan)
    app.include_router(router)
    return app


app = create_app()
