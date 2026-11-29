# Model Playground monorepo handoff

## Start in the destination checkout

> Read this handoff and the destination repo's AGENTS.md. Use the current checkout as the implementation target. Inspect its existing code and tooling before scaffolding. Deliver the first vertical slice and verify it through the browser and the eval CLI.

Rebuild Model Playground as one repo with a Python backend and a React + TypeScript frontend. Its main purpose is to explore AI agent capabilities through multi-turn conversations and evaluation. Model comparison is secondary. Artifact generation is the first agent tool. Code execution in an isolated environment is a future capability. Citation-backed document Q&A remains the first Document Intelligence milestone.

The destination repo will come from the next chat's workspace. The source checkouts below are references. Use the destination's conventions, run shell commands directly, and use the macOS Trash when a file needs removal.

## What to carry forward

Reviewed the backend at `1817a01` and the frontend at `acfd811`. The current backend delegates inference to an agent runtime. Its strongest reusable ideas sit around that boundary.

| Reuse candidate | What to take |
| --- | --- |
| [Backend fanout](/Users/wahyu/Dev/personal/model_playground_be/src/playground/sessions/fanout.py) and [cancellation test](/Users/wahyu/Dev/personal/model_playground_be/tests/test_fanout.py) | Stream multiple models concurrently, tag events with their run IDs, isolate failures, and close upstream streams on cancellation. Adapt the behavior to direct provider calls. |
| [Session service](/Users/wahyu/Dev/personal/model_playground_be/src/playground/sessions/service.py) and [stream capture](/Users/wahyu/Dev/personal/model_playground_be/src/playground/sessions/chat_capture.py) | Snapshot prompt and settings, keep final text consistent across streaming and reload, and record time to first text and total latency. Give each model its own terminal status, including when a comparison is interrupted. |
| [Pricing](/Users/wahyu/Dev/personal/model_playground_be/src/playground/pricing/service.py) and [pricing tests](/Users/wahyu/Dev/personal/model_playground_be/tests/test_pricing_service.py) | Preserve provider-reported costs. Label estimates with their rate source and date. Show missing data as unavailable. Verify rate data when you implement pricing. |
| [Model picker](/Users/wahyu/Dev/personal/model_playground_fe/src/components/ModelSelector.tsx), [system prompt control](/Users/wahyu/Dev/personal/model_playground_fe/src/components/SystemPromptControl.tsx), and [thread panel](/Users/wahyu/Dev/personal/model_playground_fe/src/components/ThreadPanel.tsx) | Adapt the model selection, editable system prompt, and response panels with per-model metrics. |
| [Browser SSE client](/Users/wahyu/Dev/personal/model_playground_fe/src/lib/sse.ts) and [stream state hook](/Users/wahyu/Dev/personal/model_playground_fe/src/lib/use-chat-stream.ts) | Keep POST streaming with `fetch`, incremental decoding, and `AbortController`. Use a smaller typed event contract and test frame boundaries, interleaved responses, and abrupt termination. |

## First vertical slice

Use these defaults if the destination has no established conventions. FastAPI and `uv` under `apps/api`, React + TypeScript and Vite under `apps/web`, and versioned fixtures and eval cases under `evals/`. Use one configured provider with at least two selectable models and a deterministic fake provider for local development and CI. The provider and frontend package manager remain open choices. The first release serves one person on their own machine. Bind the app to the local machine and use PostgreSQL with Alembic to store run history. Shared access and sign-in are outside the first release. Start the new schema from the conversation and model run requirements below. Legacy data migration is outside the initial scope.

1. **Multi-turn conversation.** Select a model and edit the system prompt. Send a message and stream the response. Use prior messages as context for a follow-up. On reload, show the saved messages and model run metadata. Keep provider secrets on the server.
2. **Interactive HTML artifact.** Ask for an interactive HTML page in a conversation. The agent calls the artifact generation tool and attaches the file to the conversation. Open the page in an interactive preview. One conversation can contain several artifacts. When the user requests a revision, save a new version of the selected artifact. Ask which artifact to revise if the request is unclear. Each message with an artifact opens the version it produced. The sandboxed preview can load libraries from a configurable list of HTTPS hosts. Include common CDNs by default. Use data included in the page. [Preview architecture decision](docs/adr/0001-isolate-artifact-previews.md)
3. **Baseline eval.** Run a versioned dataset locally from a CLI. Use the same agent and artifact tool as the web API. Compare two configurations by case. Produce JSON results and a readable summary. Document exact startup, test, and eval commands in the root README.

In Python, share a small typed generation interface between the conversation service and the eval runner. Normalize provider deltas, final output, usage, and failures there. The web API sends SSE events for start, text delta, and terminal status. Make each saved artifact version available to the conversation when the tool completes. Key events by run ID. Track status, total latency, time to first text, reported token usage, and cost when available. Close the active provider stream on cancellation. Keep completed model runs. Save one model run for each model invocation. Link it to its conversation and the user message that led to it. Record the input and system prompt snapshot, requested and resolved model identifiers when available, accepted parameters, output, timing, usage, cost provenance, and outcome. Keep a common ID in structured logs, eval results, and stored runs. Emit metadata by default and keep raw prompt and answer text out of logs. Persist product history according to the intended deployment's retention policy.

## Browser verification

Send a follow-up and check that the agent uses the earlier messages. Create a dashboard and a calculator in the same conversation. Revise the dashboard and use its new date filter. Reload the conversation and open both original artifacts and the new dashboard version. Check that the preview loads an allowed library, blocks an unlisted host, and blocks direct requests for live data.

## Secondary feature · Side-by-side comparison

The release for this feature is open. Send the same input to two models in parallel. Show each response and its metrics separately. A failure in one run must leave the other run usable. Use fake streams to verify failure isolation and cancellation.

## Evaluations from the first slice

- **Artifact case.** Create a dashboard and a calculator in one conversation. Ask the agent to add a date filter to the dashboard. Check that the revision creates one new dashboard version. Check that both original versions still open from their messages.
- **Dataset.** Start with local, versioned JSONL containing stable IDs, tags, input messages, expected answers or a rubric, and scorer identifiers. Include instruction following, structured-output validity where a chosen model supports it, and short tasks with known answers. Write prompts in natural user language. For grounded tasks, compare the final answer with the source evidence.
- **Scoring.** Start with deterministic checks such as normalized answer match, required facts where they can be checked reliably, and schema validation. Add a versioned rubric and human-reviewed examples before adding an LLM judge for open-ended output. For pairwise judging, hide model identities and check whether reversing the order changes the result. [MT-Bench judge bias study](https://arxiv.org/abs/2306.05685)
- **Run records.** Capture the dataset version or hash, code revision, scorer version, model and prompt configuration, and results per case. Report baseline-to-candidate quality deltas plus latency, tokens, cost coverage, and errors. Count missing responses and provider failures explicitly. Compare the same cases with the same scoring rules. Record repetitions when measuring variability.
- **Verification.** Test the runner and scoring logic with deterministic outputs in credential-free CI. Run small live evaluations on demand with bounded concurrency and a spend limit. Save a live baseline once provider credentials are available. Set model-quality thresholds after reviewing baseline variation and failure cases.

## Later phase · Citation-backed document Q&A

Start with born-digital PDFs and a small versioned corpus. Implement upload → parse with page provenance → chunk → index → retrieve passages → generate a cited answer. Ordinary Python application code controls the sequence. Each citation resolves to an authorized document version, page, and excerpt. Let the model signal insufficient evidence and validate its citation IDs against retrieved passages. Track corpus, parser, chunker, embedding, and retrieval configuration so a run can be investigated against its original inputs. Add workspace ownership and access checks to upload, retrieval, citation preview, and deletion.

Build a gold corpus with answerable and unanswerable questions, reference answers, and supporting pages or passages. Measure retrieval recall at a fixed `k`, answer correctness and abstention, and citation support and coverage. Keep per-question results so a missing passage can be distinguished from an answer that mishandled good evidence. [ALCE citation benchmark](https://aclanthology.org/2023.emnlp-main.398/)

Choose parsing, search, and storage based on the first corpus. Keep OCR and structured field extraction as later product decisions. Add document-specific code when this milestone starts. The shared generation interface and versioned eval records give it a place to plug in.

## Suggested skills

- `implement` when turning the first slice into repository changes.
- `playwright` when verifying the browser streaming, cancellation, and reload flows.
- `pdf` when checking page provenance against actual PDFs during the document milestone.
