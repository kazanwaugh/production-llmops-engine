import os
from uuid import uuid4

import httpx
import pytest

from src.config import Settings
from src.main import create_app
from src.semantic_cache import Answer, RedisCache, embed

EXACT = "How do I request staging Kubernetes access?"
PARAPHRASE = "What is the procedure to get permissions for the staging k8s environment?"


@pytest.fixture
async def client():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(Settings())), base_url="http://test") as client:
        yield client


async def ask(client, message=EXACT, **kwargs):
    response = await client.post("/api/chat", json={"message": message, **kwargs})
    response.raise_for_status()
    return response.json()


async def test_health(client):
    assert (await client.get("/health")).json() == {"healthy": True, "backend": "memory"}


async def test_miss_then_paraphrase(client):
    first, second = await ask(client), await ask(client, PARAPHRASE)
    assert (first["state"], second["state"]) == ("MISS", "HIT")
    assert first["text"] == second["text"]
    assert second["similarity"] >= .95 and second["tokens_saved"] > 0


async def test_unrelated_intent_does_not_reuse_answer(client):
    await ask(client)
    assert (await ask(client, "How do I reset my password?"))["state"] == "MISS"


async def test_force_refresh_does_not_populate_cache(client):
    assert (await ask(client, force_refresh=True))["state"] == "BYPASS"
    assert (await ask(client))["state"] == "MISS"


@pytest.mark.parametrize("message,opts", [(EXACT, {"private": True}), ("What is the current incident status?", {})])
async def test_restricted_requests_bypass(client, message, opts):
    result = await ask(client, message, **opts)
    assert result["state"] == "BYPASS" and result["similarity"] is None


async def test_trace_links_and_skips_generation_on_hit(client):
    miss = await ask(client)
    hit = await ask(client)
    first = (await client.get(miss["trace_url"])).json()["spans"]
    second = (await client.get(hit["trace_url"])).json()["spans"]
    assert {span["name"] for span in first} >= {"agent request", "semantic cache lookup", "embedding", "generation", "runbook tool"}
    assert {span["name"] for span in second} == {"agent request", "semantic cache lookup", "embedding"}
    by_name = {span["name"]: span for span in first}
    assert by_name["runbook tool"]["parent"] == by_name["generation"]["id"]


@pytest.mark.parametrize("distance,expected", [(.05, True), (.051, False)])
async def test_redis_cosine_distance_boundary(distance, expected):
    class FakeRedis:
        async def execute_command(self, *args):
            assert args[2] == "(@scope:{scope})=>[KNN 1 @vector $vec AS distance]"
            return [1, b"key", [b"distance", str(distance).encode(), b"answer",
                b'{"text":"test","prompt_tokens":3,"completion_tokens":2,"usd":0,"generation_ms":25}']]

    cache = RedisCache("redis://localhost")
    await cache.client.aclose()
    cache.client = FakeRedis()
    result, _ = await cache.get("scope", embed(EXACT), .95)
    assert (result is not None) == expected


@pytest.mark.skipif(not os.getenv("REDIS_URL"), reason="Redis integration requires a running Redis Search service")
async def test_real_redis():
    cache = RedisCache(os.environ["REDIS_URL"])
    scope = uuid4().hex
    answer = Answer("expected", 1, 1, 0, 100)
    try:
        await cache.initialize()
        await cache.set(scope, embed(EXACT), answer, 120)
        found, score = await cache.get(scope, embed(PARAPHRASE), .95)
        assert found == answer and score >= .95
        found, _ = await cache.get(uuid4().hex, embed(PARAPHRASE), .95)
        assert found is None
    finally:
        await cache.client.aclose()


async def test_exact_match_has_a_near_perfect_similarity(client):
    await ask(client)
    result = await ask(client)
    assert result["cached"] and result["similarity"] > .99


@pytest.mark.skipif(not os.getenv("REDIS_URL"), reason="Redis integration requires a running Redis Search service")
async def test_redis_health():
    app = create_app(Settings(redis_url=os.environ["REDIS_URL"]))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/health")
            assert response.status_code == 200
            assert response.json() == {"healthy": True, "backend": "redis"}
