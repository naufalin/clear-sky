# 02. Run and inspect a live model

Status: ready-for-agent

## Parent

[Clear Sky PRD](../PRD.md)

User stories 2–3, 7–8, 22–23.

## What to build

Use a configured live provider from the same browser conversation flow. Choose a model, edit the system prompt, and inspect the result of each model run.

## Acceptance criteria

- [ ] Offer at least two models from one configured provider. Keep provider credentials on the server.
- [ ] Send a message with the selected model and edited system prompt. Save the requested model, input, accepted settings, and resolved model identifier when available.
- [ ] Show model run status, time to first text, total latency, and reported token use. Show cost when available and label estimates with the rate source and date.
- [ ] Show unavailable metrics explicitly. Link model run logs to saved records by ID. Keep raw prompts and replies out of logs.
- [ ] Stop an active reply from the browser and close its provider stream. Save the cancellation outcome and preserve completed work.
- [ ] Show a failed model run in the conversation. Verify failure, cancellation, and abrupt stream closure with the deterministic fake.

## Blocked by

- [Issue 01. Stream and reopen a local conversation](01-stream-and-reopen-local-conversation.md)
