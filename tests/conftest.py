import pytest
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.llm import FakeLLM
from app.main import create_app

GUIDE = {
    "title": "Medication routines",
    "intro": "Hi, thanks for joining. There are no right or wrong answers.",
    "topics": [
        {
            "id": "routine",
            "title": "Daily routine",
            "goal": "Understand how the participant takes their medication day to day.",
            "opening_question": "Can you walk me through how you take your medication on a typical day?",
        },
        {
            "id": "barriers",
            "title": "Barriers",
            "goal": "Learn what makes it hard to stay on track.",
            "opening_question": "What, if anything, makes it harder to stick to your routine?",
        },
    ],
}


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(database_url=f"sqlite+aiosqlite:///{tmp_path}/test.db", llm_provider="fake")


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
async def client(settings, llm):
    app = create_app(settings, llm)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            yield c


@pytest.fixture
def guide_body() -> dict:
    return GUIDE
