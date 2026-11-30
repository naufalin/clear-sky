# Clear Sky

Clear Sky is a local playground for conversations with an AI agent. It streams replies and saves conversations and model runs in PostgreSQL. The default provider gives deterministic replies and needs no API key.

## Start the app

Install Python 3.12 or later, uv, Node.js 24, and PostgreSQL. Start PostgreSQL and create a database.

```sh
createdb -h 127.0.0.1 clear_sky
```

From the repo root, start the API in a terminal. Add your PostgreSQL user or credentials to the database URL if needed. Run one API instance per database.

```sh
cd apps/api
export DATABASE_URL='postgresql+psycopg://127.0.0.1/clear_sky'
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked uvicorn clear_sky.main:app --host 127.0.0.1 --port 8000
```

From the repo root, start the web app in a second terminal.

```sh
cd apps/web
npm ci
npm run dev
```

Open [Clear Sky](http://127.0.0.1:5173). Send a message and wait for the reply. Reload the page to reopen the conversation. Send a follow-up to see the provider use the saved messages. You can reopen the conversation later at the same URL.

## Use OpenAI

Set `OPENAI_API_KEY` in the API terminal. Set `CLEAR_SKY_PROVIDER=openai`, then start or restart the API. The web app uses the same local URL.

The default model list is `gpt-5.4-mini,gpt-5.4-nano`. Use models that support Responses API function calling. Set `OPENAI_MODELS` to a comma-separated list of at least two model IDs available to your OpenAI project. Use `CLEAR_SKY_PROVIDER=deterministic` to switch to local replies.

Choose a model and open **System prompt** to edit the instructions. Send a message, or select **Stop** while the reply streams. Open the run details below a message to see its status and metrics. Clear Sky keeps completed replies when a later run stops or fails.

OpenAI receives the saved conversation messages and the system prompt for each live run. Clear Sky stores the accepted input and settings in PostgreSQL. Run logs include the run ID and outcome.

Costs for supported OpenAI models use the verified standard rates for uncached input, cached input, and output tokens. Each estimate shows the rate source and date. The app shows missing usage or cost as **Unavailable**. [OpenAI pricing](https://developers.openai.com/api/docs/pricing)

## Create an HTML artifact

Ask for an interactive page in a conversation. For the deterministic provider, use **Create an interactive sales dashboard**. Open the preview from the reply and change the **Region** filter. Reload the conversation to open the same saved artifact version.

In OpenAI mode, the model can select the HTML creation tool and supply a title and document. The tool saves the version and completes the run with a reply that links to it. Clear Sky saves the reply and the artifact version in one database transaction.

The browser opens the HTML in a sandboxed iframe. The preview response also sets a sandbox policy for direct opens. The page can run scripts and use embedded data. The preview can load HTTPS scripts and stylesheets from approved hosts. The preview blocks data requests made with `fetch`, XMLHttpRequest, and WebSockets. This includes requests to approved library hosts. [Preview architecture decision](docs/adr/0001-isolate-artifact-previews.md)

### Configure library hosts

The preview includes `cdn.jsdelivr.net`, `cdnjs.cloudflare.com`, and `unpkg.com` by default.

To add a host, set `CLEAR_SKY_PREVIEW_EXTRA_LIBRARY_HOSTS` in the API terminal and restart the API. Use a comma-separated list of dotted ASCII hostnames. Enter each host without a scheme, port, path, or wildcard.

```sh
export CLEAR_SKY_PREVIEW_EXTRA_LIBRARY_HOSTS='assets.example.com,static.example.com'
```

Replace the example names with your library hosts. The app uses the same list in the preview policy and the OpenAI artifact tool instructions. Ask the agent to embed any data the page needs.

### Revise an artifact

Name the artifact in a follow-up or select **Revise** on its card. The agent uses the latest saved version as the source. The reply links to the new version. Open earlier versions from the messages that produced them. In OpenAI mode, an edit sends the selected version's HTML as context.

If a revision request could refer to several artifacts, the agent asks which one to change. Give its title or select **Revise** on the intended card.

With the deterministic provider, create the sales dashboard and send **Create an interactive calculator** in the same conversation. Send **Add a date filter to the dashboard**. Open version 2 and use the **Date** filter. The calculator and the original dashboard stay available.

## Run the checks

From the repo root, run the Python type check and the OpenAI adapter tests.

```sh
cd apps/api
uv run --locked mypy clear_sky migrations tests
uv run --locked python -m unittest discover -s tests
```

Create a separate database for the browser tests. From the repo root, run the TypeScript check, build, and browser tests.

```sh
createdb -h 127.0.0.1 clear_sky_test
cd apps/web
npm ci
npx playwright install chromium
npm run build
TEST_DATABASE_URL='postgresql+psycopg://127.0.0.1/clear_sky_test' npm test
```

Playwright applies the migration and starts the API and web app on local ports 8011 and 5174. Chromium checks conversations, model runs, preview isolation, and artifact revisions against the test database.

## Conversation API

`GET /api/models` returns the active provider and its selectable model IDs.

`POST /api/conversations/stream` accepts `content`, an optional `conversation_id`, a model ID, and a system prompt. Omit the conversation ID to start a conversation. Omit the model ID to use the first configured model. Set `revision_artifact_id` to select an artifact in that conversation.

The server sends JSON in Server-Sent Events. Each event includes a model run ID. The `start` event includes the conversation ID, saved user message, and initial run details. The `delta` event contains new reply text. Terminal events include the saved run details and, on completion, the saved reply.

`POST /api/model-runs/{run_id}/cancel` requests cancellation. Repeat the request safely for the same run ID. Wait for the `cancelled` event or the final run status before sending a follow-up. A reply that already completed stays saved.

`GET /api/conversations/{conversation_id}` returns saved messages and run details. `GET /api/model-runs/{run_id}` also returns the input snapshot.

`GET /api/conversations/{conversation_id}/artifact-versions/{version_id}/preview` returns the saved HTML for that conversation and version. Message attachments contain the version ID, artifact ID, version number, and title.
