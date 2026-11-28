# CCR-0123 – LLM client wiring (settings, `llm_calls`, cost on responses)

**Requested by:** be-23 · **Status:** accepted (integrator, 2026-11-28) · **Date:** 2026-11-28

## Motivation
BE-23 ships `GovernedLlmClient` (cache by `prompt_hash`, daily € budget guard, per-call cost records) around the
`anthropic`, `openai_compatible` and `mock` providers. `app/bootstrap.py` only passes `model` and `base_url` to
`create_llm_client`, so:

1. API key, cheap model, prices and daily budget are currently read by the factory from the environment (same
   variable names as `app.settings`) as a fallback – works, but bypasses `Settings` (secret masking, `.env`).
2. The client gets no `LlmCallRepository`: the cache and budget are only **per process** (in-memory), and no
   `llm_calls` rows are written, so the admin page `/admin/llm-usage` (FE-11) stays empty and
   `LLM_DAILY_BUDGET_EUR` is not enforced across workers/restarts.
3. `LlmResponse` carries no cost, so `view.llm_usage.cost_eur` is recomputed from tokens with the client's price
   table (accurate for the configured client, but not for responses produced by another config).
4. `llm_calls.rejection_reason` can only record schema failures at call time; semantic rejections from
   `judge.validate` (invented number, unknown fact ID) are kept in `judge.judgements.rejected` only.

## Exact change

Required (1 + 2), `backend/app/bootstrap.py`:

```diff
     llm = create_llm_client(
-        settings.llm_provider, {"model": settings.llm_model, "base_url": settings.llm_base_url}
+        settings.llm_provider,
+        {
+            "model": settings.llm_model,
+            "model_cheap": settings.llm_model_cheap,
+            "api_key": settings.llm_api_key,
+            "base_url": settings.llm_base_url,
+            "price_input_per_mtok_eur": settings.llm_price_input_per_mtok_eur,
+            "price_output_per_mtok_eur": settings.llm_price_output_per_mtok_eur,
+            "daily_budget_eur": settings.llm_daily_budget_eur,
+            "llm_calls": metadata.llm_calls,
+        },
     )
```

Optional (3 + 4), additive:

```diff
 class LlmResponse(Model):
     ...
     prompt_hash: NonEmptyStr
+    cost_eur: float | None = Field(default=None, ge=0.0)
```

```diff
 class LlmCallRepository(Protocol):
     ...
+    def mark_rejected(self, prompt_hash: str, reason: str) -> None: ...
```

## Affected modules
Backbone (bootstrap, domain `llm.py`, metadata ports/adapters), BE-23 (consumer), FE-11 (admin page gets data).

## Migration
Purely additive. Without the bootstrap change everything keeps working (env fallback, in-process cache). After
it: `LLM_PROVIDER=anthropic`, `LLM_API_KEY=…` (optional `LLM_MODEL`, default `claude-opus-5-5`; `LLM_MODEL_CHEAP`,
`LLM_PRICE_*`, `LLM_DAILY_BUDGET_EUR`). `.env.example` should list `LLM_PROVIDER=none|mock|anthropic|openai_compatible`.
No fixture or OpenAPI changes.
