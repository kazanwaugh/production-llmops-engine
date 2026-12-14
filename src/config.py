from pydantic import BaseModel, Field


class Settings(BaseModel):
    redis_url: str = ""
    threshold: float = Field(default=.95, ge=0, le=1)
    ttl: int = Field(default=86400, ge=1, le=86400)
    otlp_url: str = ""
    trace_base: str = ""
    openai_key: str = ""
    live_model: str = "gpt-4.1-mini"
    input_usd_per_million: float = Field(default=0.0, ge=0)
    output_usd_per_million: float = Field(default=0.0, ge=0)
