# Development

Start with the [quick start](../README.md#quick-start) and [agent walkthrough](agent-guide.md).

- `apps/api` contains the FastAPI service, migrations, tool sandboxes, and Python tests.
- `apps/web` contains the React app and Playwright tests.
- `evals` contains versioned cases for model and tool behavior.

## Run the checks

From the repo root, run the Python lint, format, and type checks. Then run the tests.

```sh
cd apps/api
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked ty check
uv run --locked python -m unittest discover -s tests
```

Use `uv run --locked ruff check --fix .` to apply lint fixes. Then use `uv run --locked ruff format .` to format Python files.

To include database-backed eval tests, set `TEST_EVAL_DATABASE_URL` to the migrated eval database before you run the Python tests. GitHub Actions runs these tests and the deterministic CLI without an OpenAI API key.

Create a separate database for the browser tests. From the repo root, run the TypeScript check, build, and browser tests.

```sh
createdb -h 127.0.0.1 clear_sky_test
cd apps/web
npm ci
npx playwright install chromium
npm run build
TEST_DATABASE_URL='postgresql+psycopg://127.0.0.1/clear_sky_test' npm test
```

Playwright applies the migration, creates test accounts, and starts the API and web app on ports 8011 and 5174. Chromium checks sign-in, account isolation, conversations, model runs, and artifact previews against the test database.

Build the [Docker images](setup.md#analyze-a-csv) to include sandbox tests. Set `TEST_CSV_SANDBOX=1` to test CSV analysis and export.
Build the Excel sandbox image and set `TEST_XLSX_SANDBOX=1` to include the workbook checks in both suites.
Build the Word sandbox image and set `TEST_DOCX_SANDBOX=1` to include the Word checks in both suites.
Build the PDF sandbox image and set `TEST_PDF_SANDBOX=1` to include the PDF checks in both suites.
Build the PowerPoint sandbox image and set `TEST_PPTX_SANDBOX=1` to include the presentation checks in both suites.

## Run baseline evals

Create a PostgreSQL database for evals. Set its URL in `EVAL_DATABASE_URL` in `.env`. From the repo root, load the settings and apply the migrations. Use a new output directory for each run.

```sh
createdb -h 127.0.0.1 clear_sky_eval
set -a
. ./.env
set +a
cd apps/api
DATABASE_URL="$EVAL_DATABASE_URL" uv run --locked alembic upgrade head
uv run --locked python -m clear_sky.evals \
  --dataset ../../evals/baseline-v1.jsonl \
  --output ../../eval-results/local
```

The deterministic provider tests the eval workflow. Its replies can fail the checks written for live models. Each case has a stable ID, tags, user messages, a scorer, and an expected result. The baseline dataset uses `exact_text`, `contains_text`, and `json_schema` to score the final reply.

Set `OPENAI_API_KEY` before you run a live comparison. Set the model IDs with `--baseline-model` and `--candidate-model`. The CLI uses the first two configured model IDs by default. To compare system prompts, select the same model twice and set `--baseline-system-prompt` and `--candidate-system-prompt`.

```sh
uv run --locked python -m clear_sky.evals \
  --dataset ../../evals/baseline-v1.jsonl \
  --output ../../eval-results/live \
  --provider openai --max-spend-usd 0.25 --concurrency 2 --repeat 2
```

The spend limit covers both configurations and all repetitions. Before each live model request, the CLI reserves the maximum input and output cost. The limit includes applicable cache-write and long-context rates. The CLI keeps the reservation for the rest of the eval. It skips requests that exceed the remaining budget. [OpenAI pricing](https://developers.openai.com/api/docs/pricing)

Open `summary.md` for the comparison and `results.json` for case results, reply text, and run IDs. The summary counts provider errors and missing replies as failures. It reports budget skips and excludes them from paired pass rates. It gives coverage counts for latency, token use, and cost. The report contains system prompts. The eval database keeps the full conversation and run records.

### Run the artifact revision eval

From `apps/api`, use the same eval database to run the artifact case.

```sh
uv run --locked python -m clear_sky.evals \
  --dataset ../../evals/artifact-revision-v1.jsonl \
  --output ../../eval-results/artifact-revision
```

The case creates a dashboard and a calculator in one conversation. It asks for a date filter without naming the artifact. The `artifact_revision` scorer checks for a clarification and verifies that the version list stays the same. The final request names the dashboard.

The scorer checks that only the dashboard gains a version. It also checks that each original message still links to its original version. It reads both original HTML documents and compares them with the versions read before the edit. The JSON report records the artifact and version IDs. The summary shows which checks pass, fail, or do not run. GitHub Actions verifies that the deterministic provider passes this case.

### Run the CSV artifact eval

Start Docker and download the sandbox image listed in [Analyze a CSV](setup.md#analyze-a-csv). From `apps/api`, use the migrated eval database and a new report directory.

```sh
uv run --locked python -m clear_sky.evals \
  --dataset ../../evals/csv-artifact-v1.jsonl \
  --output ../../eval-results/csv-artifact
```

The dataset includes quoted fields with a line break and a CSV with only a header. Each case supplies one attachment and the expected JSON. The scorer checks that Python runs before HTML creation and that the reply links to one saved artifact. It reads the embedded JSON in the saved HTML and compares it with the expected data.

The browser tests use the same fixtures. They open the saved page and verify that its button reveals the expected count.

Open `summary.md` for the check results. Inspect `csv_artifact_result` in `results.json` for the tool actions, artifact version ID, and expected and actual JSON. GitHub Actions runs this eval with the deterministic provider and Docker.

Add `--provider openai --max-spend-usd 0.15` to compare live configurations. The CLI reserves spend for both model requests. If the HTML request would exceed the limit, the eval keeps the analysis run details and marks the attempt **budget skipped**.

## Conversation API

FastAPI serves interactive API documentation at `http://127.0.0.1:8000/docs` when the API is running. Use the routes below to work with the stream and saved results.

`POST /api/session` accepts a username and password and sets the session cookie. `GET /api/session` returns the signed-in account and its `is_owner` flag. `DELETE /api/session` revokes the session and clears the cookie. Send the matching `Origin` header on requests that change data.

`GET /api/usage` returns the signed-in account's `used`, `limit`, and `resets_at` values. Usage includes active reservations. Requests that exceed the allowance before a run starts return HTTP `429` with a `Retry-After` header. If a later model step reaches the limit, the stream reports a failed run with the quota message.

`GET /api/models` returns the default provider, its selectable models, and their reasoning options. The `groups` list describes the provider catalogs. Each group has a `provider_id`, a status, a `selectable` flag, a `tools_enabled` flag, and model entries. Check the model's `supports_tools` flag for artifact and CSV support.

The owner can list provider settings with `GET /api/provider-settings`, discover models with `POST /api/provider-settings/test`, and add a connection with `POST /api/provider-settings`. Use `PUT /api/provider-settings/{connection_id}` to edit a saved connection. Set `tool_models` to the selected model IDs that support streamed function calls. The API keeps the saved API key in edit requests that omit `api_key` and use the same base URL. Responses omit API keys.

The owner can list MCP servers with `GET /api/mcp-servers` and discover tools with `POST /api/mcp-servers/test`. Use `POST /api/mcp-servers` to save a server or `PUT /api/mcp-servers/{server_id}` to edit it. A save requires a `name`, an approved `endpoint`, and a list of selected tool names in `tools`. To keep a saved token for an unchanged endpoint, omit `bearer_token`. Send an empty string to clear it. Responses omit tokens. Set `mcp_server_id` in a Chat stream request to offer that server's tools. [MCP setup](setup.md#connect-an-mcp-server)

Run records include the selected `provider` and the ordered `steps` list. Older runs have `provider: null`. A step has a `kind`, `status`, `duration_ms`, and available `usage` and `cost`. A model request can record an `artifact_action` of `create` or `revise`. It can also record a `reasoning_summary` when the provider sends one. Runs saved before step recording have an empty list. Failed runs include `provider_error` when Clear Sky can identify a provider error.

`GET /api/model-runs/{run_id}` includes `csv_analysis` with the saved `code` and `result_json` when available. `result_json` contains the serialized JSON from the Python step. The browser requests these details when you expand the Python section.

`GET /api/conversations` lists saved conversations by latest activity. Use `q` to search titles and messages. Use `limit` and `offset` to page through results. `PATCH /api/conversations/{conversation_id}` saves a new `title`.

`POST /api/conversations/stream` accepts `content`, an optional `conversation_id`, a `provider`, a `model`, and a system prompt. Use a `provider_id` from `GET /api/models` for `provider`. The API uses the default provider if you omit that field. It uses the provider's first model if you omit `model`. Set `reasoning_effort` to select an effort. Omit the conversation ID to start a conversation. Set `revision_artifact_id` to select an artifact in that conversation.

Set `csv_attachment` to an object with `filename` and `content` to attach a CSV to a conversation. The `start` event and the saved conversation return `csv_file` with its filename and size.

The server sends JSON in Server-Sent Events. Each event includes a model run ID. The `start` event includes the conversation ID, saved user message, and initial run details. The `delta` event contains new reply text. The `run_steps` event carries the current ordered list of recorded steps. The `reasoning_summary` event carries the current summary text for the zero-based `step_index`. Replace that step's previous summary with the new text. The `tool_started` event gives the tool action. A remote CSV run sends `analyze_csv` and then `summarize_csv` for a chat reply or `create` for an artifact. A retry that reuses saved JSON starts at the second action. Terminal events include saved run details and, on completion, the saved reply.

`POST /api/model-runs/{run_id}/retry` starts a new run for the latest failed turn. Send a JSON object with optional `provider`, `model`, and `reasoning_effort` fields. The API reuses the provider from the failed run when you omit it. The stream returns the existing user message. When the retry reuses a saved CSV result, its run settings include `csv_result_run_id` with the ID of the run that computed it.

`POST /api/model-runs/{run_id}/cancel` requests cancellation. Repeat the request safely for the same run ID. Wait for the `cancelled` event or the final run status before sending a follow-up. A reply that already completed stays saved.

`GET /api/conversations/{conversation_id}` returns saved messages and run details. `GET /api/model-runs/{run_id}` also returns the input snapshot.

`GET /api/comparisons` lists saved pairs. `GET /api/comparisons/{comparison_id}` returns the pair and its two conversations.

`POST /api/comparisons/stream` accepts an optional comparison ID, one prompt, and two agent configurations in lane order. Each agent can specify its own `provider`, `model`, and `revision_artifact_id`. A revision target must belong to that lane. The owner can set `mcp_server_id` on each agent to offer that server's selected tools. Each lane saves its own server selection in its run settings. Both agents need CSV support to accept a shared file. The API saves both runs in one transaction. It sends a comparison event, then wraps reply events with a lane index of `0` or `1`. The two runs share a `comparison_turn_id`.

For a comparison run, send an empty JSON object to `POST /api/model-runs/{run_id}/retry`. The API restores that lane's model, provider, and MCP server selection from the failed run.

`GET /api/conversations/{conversation_id}/artifact-versions/{version_id}/preview` returns the saved HTML for that conversation and version. Message attachments contain the version ID, artifact ID, version number, title, and any download filename.

`GET /api/conversations/{conversation_id}/artifact-versions/{version_id}/source` returns the same document as plain text. The artifact workspace uses this endpoint for source and downloads.

`GET /api/conversations/{conversation_id}/artifact-versions/{version_id}/download` returns the saved CSV, XLSX, DOCX, PDF, or PPTX as a file attachment. The endpoint requires access to the conversation. The file stays with its reply. A PowerPoint export records a `pptx_generation` step and a `generate_pptx` tool action. Other file exports use the same naming pattern.
