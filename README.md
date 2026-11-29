# Clear Sky

Clear Sky is a local playground for conversations with an AI agent. It streams replies and saves conversations in PostgreSQL. The current provider gives deterministic replies and needs no API key.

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

## Run the checks

From the repo root, run the Python type check.

```sh
cd apps/api
uv run --locked mypy clear_sky migrations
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

Playwright applies the migration and starts the API and web app on local ports 8011 and 5174. Chromium verifies partial replies, saved conversations, and follow-up context against the test database.

## Conversation API

`POST /api/conversations/stream` accepts a message in `content` and an optional `conversation_id`. Omit the ID to start a conversation. The server sends JSON in Server-Sent Events. Each event includes a model run ID.

The `start` event includes the conversation ID and saved user message. The `delta` event contains new reply text. The `completed` event contains the saved reply. The `failed` event indicates a failed model run.

`GET /api/conversations/{conversation_id}` returns saved messages and model runs. The browser uses it when you reopen a conversation.
