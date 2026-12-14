from contextlib import asynccontextmanager
import os
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, StringConstraints
from redis.exceptions import RedisError

from .backend import Agent
from .config import Settings
from .semantic_cache import MemoryCache, RedisCache
from .tracing import tracing

Short = Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=1000)]


class Chat(BaseModel):
    message: Short
    session_id: Short = "demo"
    force_refresh: bool = False
    private: bool = False


def create_app(settings=None, cache=None):
    settings=settings or Settings(redis_url=os.getenv("REDIS_URL",""),
        threshold=os.getenv("SEMANTIC_CACHE_THRESHOLD",".95"),
        otlp_url=os.getenv("OTLP_TRACES_URL",""),trace_base=os.getenv("TRACE_DASHBOARD_URL",""),
        openai_key=os.getenv("OPENAI_API_KEY",""),live_model=os.getenv("OPENAI_MODEL","gpt-4.1-mini"),
        input_usd_per_million=os.getenv("INPUT_USD_PER_MILLION","0"),
        output_usd_per_million=os.getenv("OUTPUT_USD_PER_MILLION","0"))
    cache=cache or (RedisCache(settings.redis_url) if settings.redis_url else MemoryCache())
    tracer,local,provider=tracing(settings.otlp_url)
    agent=Agent(settings,cache,tracer)
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
    propagator=TraceContextTextMapPropagator()

    @asynccontextmanager
    async def lifespan(app):
        if isinstance(cache,RedisCache):
            await cache.initialize()
        yield
        if isinstance(cache,RedisCache):
            await cache.client.aclose()
        provider.shutdown()

    app=FastAPI(title="Venue Ops",lifespan=lifespan)

    @app.get("/",response_class=HTMLResponse)
    async def home():
        return Path(__file__).with_name("cockpit.html").read_text()

    @app.get("/health")
    async def health():
        try:
            healthy=await cache.health()
        except (RedisError,OSError):
            healthy=False
        return JSONResponse({"healthy":healthy,"backend":"redis" if isinstance(cache,RedisCache) else "memory"},
                            status_code=200 if healthy else 503)

    @app.get("/metrics")
    async def metrics():
        return agent.totals.copy()

    @app.get("/traces/{trace_id}")
    async def trace(trace_id: str):
        rows=local.get(trace_id)
        if not rows:
            raise HTTPException(404,"Trace not found")
        return {"trace_id":trace_id,"spans":rows}

    @app.post("/api/chat")
    async def chat(body:Chat, traceparent: Annotated[str|None,Header()] = None):
        from opentelemetry.context import attach, detach
        token=attach(propagator.extract({"traceparent":traceparent}) if traceparent else propagator.extract({}))
        try:
            # This public coursework build uses one fixed demo scope. Production maps authenticated identity to a tenant.
            result=await agent.chat(body.message,"venue-demo",body.session_id,body.force_refresh,body.private)
        except (RedisError,httpx.HTTPError):
            raise HTTPException(503,"A backing service failed") from None
        finally:
            detach(token)
        result["trace_url"]=(settings.trace_base.rstrip("/")+"/trace/"+result["trace_id"]
                             if settings.trace_base else "/traces/"+result["trace_id"])
        return result

    return app


app=create_app()
