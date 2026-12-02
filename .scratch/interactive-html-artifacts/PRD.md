# PRD: Local Model Playground with interactive HTML artifacts

Status: ready-for-agent

## Problem Statement

I want to explore what an AI agent can do across a conversation. My main test is whether the agent can turn a request into a page I can use, then revise the right page after a follow-up. I need to reopen earlier results and check agent behavior with the same test cases as I change model settings.

## Solution

Build a Model Playground for one person on their own machine. The browser streams agent replies and saves conversations for later use. The first tool creates interactive HTML artifacts that open in a sandboxed preview. A conversation can contain several artifacts, and each revision saves a new version of the selected artifact. A local eval CLI uses the same agent and tool to check conversation and artifact behavior.

## User Stories

1. As a local user, I want to run the playground on my machine, so that I can explore agent behavior in my own workspace.
2. As a local user, I want to choose from at least two models, so that I can run the agent with different model configurations.
3. As a local user, I want to edit the system prompt, so that I can test how instructions affect agent behavior.
4. As a local user, I want to see replies as they arrive, so that I can read them before the model run ends.
5. As a local user, I want to send follow-up messages, so that the agent can use context from earlier messages.
6. As a local user, I want to reopen a saved conversation after a reload, so that I can read earlier replies and continue working.
7. As a local user, I want to stop an active response, so that I can end a model run and keep earlier completed work.
8. As a local user, I want to see when a model run or tool call fails, so that I can decide whether to try again.
9. As a local user, I want to ask for a page in plain language, so that the agent can create an interactive HTML artifact.
10. As a local user, I want to open a preview from the message that produced it, so that I can see and use the page in the app.
11. As a local user, I want the page to support actions such as sorting a table or filtering a chart, so that I can explore its data.
12. As a local user, I want generated pages to contain their data, so that the controls can work without a live data source.
13. As a local user, I want previews to load libraries from common CDNs, so that generated pages can use existing components and charts.
14. As a local user, I want to configure allowed library hosts, so that I can use libraries from another HTTPS host when I need them.
15. As a local user, I want generated pages to run in a separate browser context, so that their scripts cannot read the app's conversation data.
16. As a local user, I want one conversation to contain several artifacts, so that I can create related pages in the same conversation.
17. As a local user, I want to name an artifact in a revision request, so that the agent updates the page I mean.
18. As a local user, I want the agent to ask which artifact to revise when my request is unclear, so that it does not change the wrong page.
19. As a local user, I want an artifact revision to save a new version, so that I can still open each earlier version.
20. As a local user, I want an earlier message to open the exact version it produced, so that I can review the result from that point in the conversation.
21. As a local user, I want earlier versions to stay available if a revision fails, so that I can continue from work I already have.
22. As a local user, I want to see model run status and timing, so that I can see how long each invocation took and when text began to arrive.
23. As a local user, I want to see token use and cost when available, so that I can understand what a model run used.
24. As an evaluator, I want to run a versioned set of eval cases from the CLI, so that I can repeat the same checks.
25. As an evaluator, I want to compare two configurations on the same cases, so that I can measure changes with the same scoring rules.
26. As an evaluator, I want a case that creates two artifacts and revises one, so that I can check artifact identity and version history.
27. As an evaluator, I want JSON results and a readable summary, so that I can inspect individual cases and compare results.
28. As an evaluator, I want provider errors and missing responses counted in the results, so that failures do not disappear from the summary.
29. As an evaluator, I want live evals to have concurrency and spend limits, so that I can control resource use.
30. As a developer, I want to run browser and eval checks with a deterministic fake provider, so that local tests and CI can run without credentials.
31. As a developer, I want startup, test, and eval commands in the README, so that I can reproduce the checks.

## Implementation Decisions

- Build a Python 3.12+ FastAPI backend and a React, Vite, and strict TypeScript frontend in one repo. Use uv, Pydantic v2, SQLAlchemy 2, PostgreSQL, and Alembic. Bind the app to the local machine and keep provider credentials on the server.
- Use one live provider with at least two selectable models. Provide a deterministic fake that emits text, tool calls, and failures through the same provider interface.
- Share one typed agent entry point between the conversation service and the eval CLI. Both use the same artifact tool. The agent can respond with text or request the tool as part of a conversation.
- Use POST streaming with Server-Sent Events. Identify model events by model run ID. Report a completed artifact version only after the backend saves it and links it to the conversation.
- Save each attempt to answer a user message as a model run. A run that analyzes a CSV and creates an artifact can use two model requests. Save their combined token use and cost with the run. Label known figures as partial when a request has no figures. Link each model run to the conversation and the user message that started it. Record the input and system prompt, accepted settings, requested and resolved model identifiers when available, output, and outcome.
- Track time to first text, total latency, reported token use, and cost when available. Keep provider-reported costs. Label estimates with the rate source and date. Show unavailable values explicitly. Use model run IDs to link logs, stored records, and eval results. Keep raw prompts and replies out of logs.
- On cancellation, close the active provider stream and record the model run outcome. Preserve completed model runs and saved artifact versions.
- Give each artifact its own identity within the conversation. Save each generated HTML file as an artifact version. Link the message to that version. A revision must target an artifact in the current conversation. If the target is unclear, ask the user before saving a revision.
- Run generated HTML in a sandboxed iframe with an opaque origin. Load libraries from a configurable list of HTTPS hosts. Include common CDNs by default. Use embedded page data and block direct requests for live data.
- Use versioned JSONL eval cases with stable IDs, tags, input messages, expected results, and scorer identifiers. Use deterministic checks for known answers, instruction following with clear pass criteria, and structured output where the selected model supports it.
- Record the dataset version or hash, code revision, scorer version, model and prompt configuration, and results per case. Report quality changes, latency, token use, cost coverage, and errors. Record repetitions when measuring variation. Run live evals on demand with bounded concurrency and a spend limit.

## Testing Decisions

- Use the browser conversation flow as the main acceptance test. Exercise the real app and persistence with the deterministic fake at the provider boundary. Check streamed replies, follow-up context, final reply text after reload, cancellation, and failure messages.
- In the browser, create a dashboard and a calculator in one conversation. Ask for a date filter on the dashboard and use the filter. Reload and open the two originals and the new dashboard version from their messages.
- Test preview isolation in the browser. Check that a library loads from an allowed host and that the preview blocks an unlisted host and scripted live data requests. Check that generated scripts cannot read the app's conversation state.
- Run the eval CLI against the same agent entry point. For the artifact case, check that the dashboard gets exactly one new version and that the calculator keeps its version. Check that the original messages still refer to their original versions. Also check that an unclear revision request produces a clarification before any version changes.
- Check that the CLI produces JSON results and a readable summary with the expected case outcomes, metrics, and error counts. Run the deterministic checks in CI without provider credentials. Save a small live baseline when credentials are available.
- Use the previous playground's tests for stream cancellation, final text capture, and saving visualization HTML as prior art. Assert user-visible or API-visible outcomes at the browser and CLI boundaries. Use focused tests for stream framing and scoring rules where those boundaries cannot show the fault clearly.

## Out of Scope

- Side-by-side model comparison in the browser.
- Sign-in, shared access, and legacy data migration.
- Artifact formats other than interactive HTML and live API data in previews.
- Server-side execution of generated code and image generation.
- Citation-backed document Q&A, which is a later milestone.
- LLM judging of open-ended outputs in the baseline eval.

## Further Notes

The preview host list is a local setting. The first release can expose it through app configuration. The acceptance checks use a dashboard with embedded data and a separate calculator as example artifacts.

[Scope handoff](../../handoff.md) · [Domain glossary](../../GLOSSARY.md) · [Preview architecture decision](../../docs/adr/0001-isolate-artifact-previews.md)
