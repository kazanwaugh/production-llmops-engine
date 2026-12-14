# AI Prompt and Verification Log

## Prompt brief

Reconstructed from the requirements used for the implementation. Build a containerized FastAPI runbook assistant with Redis semantic search, a bypass option, OpenTelemetry spans, a monitoring UI and automated checks for similarity and trace context.

## Audit 1 · Redis TAG filter grouping

The first Redis query put a scope filter in literal curly braces. RediSearch needs parentheses around the filter before the KNN clause.

```diff
- "{@scope:{" + scope + "}}=>[KNN 1 @vector $vec AS distance]"
+ "(@scope:{" + scope + "})=>[KNN 1 @vector $vec AS distance]"
```

The adapter test checks the emitted grammar. It also checks that an exact distance of 0.05 is accepted and 0.051 is rejected. The real Redis integration test uses a unique scope to verify cross-scope misses. It requires a Redis Search service.

## Audit 2 · Trace sampler inherited from the host

The first trace test returned 404. The host set a sampler that suppressed these application spans. The standalone demo now chooses its own sampler so the trace UI can display every recorded request.

```diff
- TracerProvider(resource=Resource.create({"service.name": "venue-ops"}))
+ TracerProvider(sampler=ALWAYS_ON, resource=Resource.create({"service.name": "venue-ops"}))
```

The trace test now checks that the tool span is a child of generation and that cache hits skip generation. The local inspector retains up to 150 traces. A production deployment needs an explicit sampling and retention policy.

## Verification

Ten local tests passed. The real Redis test requires the Compose stack or a configured service. Cloud deployment, Docker health, and hosted trace capture still need verification.
