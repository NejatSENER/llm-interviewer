LONG = "I keep the box next to the coffee machine so I see it every single morning."


async def test_health(client):
    assert (await client.get("/health")).json() == {"status": "ok"}


async def test_rejects_duplicate_topic_ids(client, guide_body):
    body = {**guide_body, "topics": [guide_body["topics"][0]] * 2}
    assert (await client.post("/guides", json=body)).status_code == 422


async def test_full_interview_flow(client, guide_body):
    guide = (await client.post("/guides", json=guide_body)).json()

    start = await client.post("/sessions", json={"guide_id": guide["id"]})
    assert start.status_code == 201
    sid = start.json()["session_id"]
    assert guide_body["topics"][0]["opening_question"] in start.json()["message"]

    short = (await client.post(f"/sessions/{sid}/messages", json={"text": "Mornings."})).json()
    assert short["action"] == "follow_up"

    moved = (await client.post(f"/sessions/{sid}/messages", json={"text": LONG})).json()
    assert moved["action"] == "next_topic"
    assert moved["topic_id"] == "barriers"

    end = (await client.post(f"/sessions/{sid}/messages", json={"text": LONG})).json()
    assert end["status"] == "completed"

    session = (await client.get(f"/sessions/{sid}")).json()
    assert session["covered"] == ["routine", "barriers"]
    assert len(session["turns"]) == 7
    assert session["summary"]["ungrounded_quotes"] == []

    again = await client.post(f"/sessions/{sid}/messages", json={"text": "one more"})
    assert again.status_code == 409


async def test_unknown_session_returns_404(client):
    assert (await client.get("/sessions/nope")).status_code == 404
