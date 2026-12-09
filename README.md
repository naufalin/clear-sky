# Clear Sky

Clear Sky is a local playground for exploring what AI agents can do. Chat with different models, watch their tool calls, and turn data into interactive pages and files.

[Quick start](#quick-start) · [Setup guide](docs/setup.md) · [Development](docs/development.md) · [How the agent works](docs/agent-guide.md)

![Clear Sky Chat with the activity timeline and a CSV-backed dashboard open beside the conversation](docs/screenshots/chat.jpg)

## What you can do

- **Chat and compare.** Stream replies, resume saved chats, or send the same prompt to two agents in Compare.
- **Choose your provider.** Use OpenAI, OpenRouter, SubQ, or a custom endpoint that supports OpenAI Chat Completions.
- **Connect MCP tools.** Use approved remote tools such as Microsoft Learn search in Chat or in either Compare lane. [MCP setup](docs/setup.md#connect-an-mcp-server)
- **Inspect each run.** Review tool activity, response timing, token use, and cost when the provider supplies enough data.
- **Work with data.** Analyze a CSV in local Docker. Create and revise interactive HTML, or download CSV, Excel, Word, PDF, and PowerPoint files.

![Clear Sky Compare showing GPT-6 Luna and SubQ Savant answering the same Rust prompt](docs/screenshots/compare.jpg)

## Quick start

Install Python 3.12 or later, [uv](https://docs.astral.sh/uv/), Node.js 24, and PostgreSQL. Start PostgreSQL, then run these commands from the repo root.

```sh
createdb -h 127.0.0.1 clear_sky
cp -n .env.example .env
```

Set `DATABASE_URL` in `.env` if PostgreSQL needs a username or password. Then start the API.

```sh
cd apps/api
uv sync --locked
uv run --locked --env-file ../../.env alembic upgrade head
uv run --locked --env-file ../../.env python -m clear_sky.accounts create owner
uv run --locked --env-file ../../.env uvicorn clear_sky.main:app --host 127.0.0.1 --port 8000
```

Pick a password when the account command prompts you.

From the repo root, start the frontend in a second terminal.

```sh
cd apps/web
npm ci
npm run dev
```

Open [Clear Sky](http://127.0.0.1:5173), sign in as `owner`, and ask **Create an interactive calculator**. The default deterministic provider needs no API key. Use the [setup guide](docs/setup.md) to connect a live model or enable the Docker tools.

## For developers

The API uses FastAPI, SQLAlchemy, and PostgreSQL. The frontend uses React, TypeScript, and Vite.

- [Setup and usage](docs/setup.md) covers accounts, provider keys, and artifact tools.
- [Development](docs/development.md) covers checks, evals, and the API.
- [Agent walkthrough](docs/agent-guide.md) follows a request from the browser through the model and tools.
