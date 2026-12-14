# Venue Ops · Production LLMOps Engine

Venue Ops is a small runbook assistant with a Redis semantic cache and OpenTelemetry traces. It covers two fictional support topics for a reproducible classroom demo.

```mermaid
flowchart TD
    Browser["Browser / HTTPS ingress"] --> API["FastAPI request span"]
    API --> Policy["Cache eligibility"]
    Policy --> Redis["Redis Search / HNSW"]
    Redis -->|Hit| Reply["Response"]
    Redis -->|Miss| Runbook["Runbook tool and generation"]
    Policy -->|Bypass| Runbook
    Runbook -->|Eligible miss| Store["Save with TTL"]
    Runbook --> Reply
    API -.-> Trace["OTLP / Jaeger"]
```

## Run on a Mac with Docker Desktop

From this folder:

```bash
docker compose up --build -d
docker compose ps
curl -fsS http://127.0.0.1:8511/health
docker compose exec api python -m pytest -v
```

Open http://127.0.0.1:8511. Jaeger runs at http://127.0.0.1:16686. The health result should report backend `redis`. If 8511 is occupied, use `HOST_PORT=8512 docker compose up --build -d` and open port 8512.

### Keyless development fallback

```bash
uv sync --locked --python 3.12
uv run --locked uvicorn src.main:app --port 8511
uv run --locked pytest -v
```

This path uses in-memory search and the built-in trace viewer. The Redis integration test is skipped unless a Redis Search service is configured. It is a development check. Cloud and container verification need the deployed stack.

## Cache and telemetry

Redis 8 includes the Search module. A hash stores the vector, scope, and answer payload under a 24-hour TTL. HNSW uses M=16 and efConstruction=100. Query vectors are 64-dimensional, normalized, and built from local domain concepts plus hashed lexical features. They are deterministic demo embeddings tuned to these topics. The benchmark should be rerun if the encoder or scope changes.

Redis returns cosine distance. Similarity is 1 minus distance. A hit requires similarity at least 0.95 within the same versioned tenant, intent, and model scope. The public demo has one fixed tenant isolated from real accounts. In production the tenant must come from authenticated identity. Unknown, private, time-sensitive, and forced-refresh requests bypass shared cache reads and writes.

OpenTelemetry links generation, lookup, embedding and tool spans to the request. Requests carry a hashed session identifier. The trace avoids raw prompts, credentials, and arbitrary tool payloads. Jaeger receives OTLP exports. The cockpit also displays recent spans locally. Its simulated backend reports approximate usage and zero API spend, with a short synthetic generation delay. The optional provider reports actual tokens and computes USD from configured rates. Use the provider's published rates for your model and record observed performance on your deployment.

## Configuration

| Setting | Purpose |
| --- | --- |
| HOST_PORT | Local browser port, 8511 by default |
| REDIS_URL | Redis endpoint, supplied by Compose |
| SEMANTIC_CACHE_THRESHOLD | Similarity cutoff, 0.95 by default |
| OTLP_TRACES_URL | OTLP HTTP spans endpoint |
| TRACE_DASHBOARD_URL | Base URL used for Jaeger links |
| OPENAI_API_KEY | Optional, supplied at runtime |
| OPENAI_MODEL | Optional provider model |
| INPUT_USD_PER_MILLION / OUTPUT_USD_PER_MILLION | Set fees when using live generation |

Compose uses a persistent Redis data volume, an internal cache network, and a Redis health dependency. The multistage image installs locked dependencies and uses an unprivileged runtime user. It excludes credentials and local environments. See [deployment](docs/DEPLOY.md) and [audit](ai_prompt_log.md).

The workspace run passed ten local tests. The two Redis integration tests were skipped. Verify Redis, Jaeger, and the hosted URL in the target environment.
