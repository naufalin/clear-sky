# 06. Run and compare baseline evals from the CLI

Status: complete

## Parent

[Clear Sky PRD](../PRD.md)

User stories 24–25, 27–31.

## What to build

Run a versioned dataset through the same agent entry point the browser uses. Compare two model or prompt configurations with the same cases and scoring rules.

## Acceptance criteria

- [x] Run deterministic JSONL cases with stable IDs, tags, expected results, and scorer identifiers. Cover known answers, instruction following, and structured output where supported.
- [x] Produce JSON results and a readable summary. Count provider errors and missing responses.
- [x] Record dataset and scorer versions, code revision, model and prompt configuration, and per-case outcomes.
- [x] Report quality changes, latency, token use, and cost coverage. Record repetitions when measuring variation.
- [x] Enforce concurrency and spend limits for on-demand live evals. Save a small live baseline when credentials are available.
- [x] Run deterministic eval checks in CI without provider credentials. Document the eval commands in the README.

The live baseline requires an OpenAI API key. The budget tests use simulated OpenAI responses.

## Blocked by

- [Issue 02. Run and inspect a live model](02-run-and-inspect-live-model.md)
