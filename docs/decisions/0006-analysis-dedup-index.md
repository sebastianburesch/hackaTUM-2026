# 0006 – Analysis de-duplication only for succeeded analyses

**Status:** accepted · **Owner:** backbone

## Context
An analysis is identified by repository, commit and configuration hash. Requests for an already analysed state must
reuse it (Abschnitt 10), but a failed or cancelled analysis must not block a retry.

## Decision
The partial unique indexes on `analyses` cover only `status = 'succeeded'` (separately for `kind = 'repo'` and
`kind = 'system'`). Running or queued duplicates are found by the service (`find_active`) and answered with the
existing job; finished ones are returned as `deduplicated`.

## Consequences
Retries after failures are always possible; at most one succeeded analysis exists per state.
