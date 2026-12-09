# Clear Sky

Clear Sky is a local playground for conversations with an AI agent. It streams replies and saves conversations and model runs in PostgreSQL. The default provider gives deterministic replies and needs no API key.

Start with [How the Clear Sky agent works](docs/agent-guide.md) for a code tour of chat, tools, CSV analysis, and artifacts.

## Start the app

Install Python 3.12 or later, uv, Node.js 24, and PostgreSQL. Start PostgreSQL and create a database.

```sh
createdb -h 127.0.0.1 clear_sky
```

From the repo root, copy [the settings template](.env.example) to `.env`. Add your PostgreSQL user or credentials to `DATABASE_URL` if needed. Git ignores `.env`.

```sh
cp -n .env.example .env
```

Start the API with the commands below. They load `.env` from the repo root. Run one API instance per database.

```sh
cd apps/api
uv sync --locked
uv run --locked --env-file ../../.env alembic upgrade head
uv run --locked --env-file ../../.env uvicorn clear_sky.main:app --host 127.0.0.1 --port 8000
```

Exported variables in the API terminal take precedence over `.env`. If the API still uses the old provider, run `unset CLEAR_SKY_PROVIDER` before you restart it.

From the repo root, start the web app in a second terminal.

```sh
cd apps/web
npm ci
npm run dev
```

Create your first user with the commands in [Set up local accounts](#set-up-local-accounts). Open [Clear Sky](http://127.0.0.1:5173) and sign in. Send a message and wait for the reply. Open a saved chat from the conversation sidebar and send a follow-up.

Chat and Compare fill the browser viewport. Replies and composers keep a narrower reading width on wide screens.
The composer starts in the center of a new chat and moves below the replies after you send your first message.

**Activity** shows model requests and tool steps while a reply runs. Expand a finished run to review its steps. If a step fails, the timeline shows the error and any available retry. Compare shows a timeline in each lane.

OpenAI and OpenRouter can stream a **Reasoning summary** within each model step. The summary uses the same provider request and stays with the saved step. On OpenRouter, the selected route must return an explicit summary. Runs without a summary still show regular activity. [OpenAI reasoning summaries](https://developers.openai.com/api/docs/guides/reasoning#reasoning-summaries), [OpenRouter reasoning details](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens#reasoning_details-array-structure)

Press **⌘ Enter** in the message field to send. Press **Enter** to add a line.

Use the sidebar icon to hide or show conversation history. Clear Sky remembers your desktop choice in this browser. On a phone, open the sidebar when you need it. Press **Escape** or select outside it to close it.

On a phone, the sidebar slides in when you tap its icon. With reduced motion, it fades in place.

Use **Appearance** next to your username in Chat or in the Compare header. Select **System**, **Light**, or **Dark**. Clear Sky remembers your choice in this browser. Artifact previews keep the colors in the saved HTML.

Search saved titles and messages in the sidebar. The first message supplies the title. Select **Rename** to change it. Replies support Markdown. Use **Copy code** to copy a code block.

Use **Copy message** or **Copy reply** in Chat and Compare. Copying a reply preserves its Markdown. Use **Reuse prompt** to add an earlier message to the end of your draft. Review the draft before you send it.

## Set up local accounts

Run these commands from `apps/api`. Apply the latest migration before you create an account.

```sh
uv sync --locked
uv run --locked --env-file ../../.env alembic upgrade head
uv run --locked --env-file ../../.env python -m clear_sky.accounts create owner
uv run --locked --env-file ../../.env python -m clear_sky.accounts claim-history owner
```

Choose your own username in place of `owner`. Use 3 to 64 letters, digits, dots, underscores, or hyphens. Start with a letter or digit. The command uses lowercase usernames. Enter a password of 6 to 256 characters when prompted.

`claim-history` assigns unowned conversations to the selected account, including both lanes of saved comparisons. Messages, runs, CSVs, and artifacts follow their conversation. Run it for your account to see the work saved before sign-in.

Use these commands to manage another account. The reset and disable commands revoke that account's sessions. Disabling an account keeps its saved work.

```sh
uv run --locked --env-file ../../.env python -m clear_sky.accounts create guest
uv run --locked --env-file ../../.env python -m clear_sky.accounts reset-password guest
uv run --locked --env-file ../../.env python -m clear_sky.accounts disable guest
```

Use **Sign out** in the sidebar or in the Compare header. Each account can open its own conversations, comparisons, saved runs, CSVs, and artifacts. Sessions last seven days. Clear Sky limits repeated sign-in attempts by username and client address.

### Set daily request limits

In Chat, **Daily requests** above your username shows usage, the limit, and the reset time in your local time zone.

Set `CLEAR_SKY_DAILY_REQUEST_LIMIT` in `.env` to change the default from 100 requests per account. Restart the API after changing the default. Use the account command from `apps/api` to inspect usage or give an account a different allowance. Account overrides take effect for new requests.

```sh
uv run --locked --env-file ../../.env python -m clear_sky.accounts limit owner
uv run --locked --env-file ../../.env python -m clear_sky.accounts limit owner 300
uv run --locked --env-file ../../.env python -m clear_sky.accounts limit guest 25
uv run --locked --env-file ../../.env python -m clear_sky.accounts limit guest default
```

Each OpenAI or OpenRouter request uses one slot. Each Compare lane uses the slots for its own calls. Retries, CSV summaries, and extra HTML requests also use slots. The local deterministic provider and local Python steps use zero slots. The allowance resets at midnight UTC. Set an allowance of `0` to pause remote requests for an account.

Clear Sky reserves the first request slot for each lane together. It releases a slot if the run stops before it uses that reservation. Provider attempts count once Clear Sky starts the call, including provider errors. If the limit stops the CSV summary or HTML request, retry after the reset to reuse the saved data.

For a hosted app, serve the web app and `/api` under one HTTPS origin. Set `CLEAR_SKY_PUBLIC_ORIGIN` to that exact origin, such as `https://clear-sky.example.com`. This sets the allowed host and enables secure session cookies. If you use a reverse proxy, configure Uvicorn to trust forwarded client addresses from that proxy only.

## Use OpenAI

In `.env`, uncomment `OPENAI_API_KEY` and set it to your key. Set `CLEAR_SKY_PROVIDER=openai`. Restart the API with the startup command above and refresh the web app.

Leave `OPENAI_MODELS` unset or blank to discover models from your OpenAI project. Clear Sky shows models with known support for its Responses API tools. It selects GPT-6 Luna first when available. [OpenAI model list](https://developers.openai.com/api/reference/resources/models/methods/list)

To override discovery, set `OPENAI_MODELS` to at least two model IDs. Put your default model first. Use models that your OpenAI project can call with Responses API function calling. Use `CLEAR_SKY_PROVIDER=deterministic` to switch to local replies.

Choose a model and open **System prompt** to edit the instructions. Select **Reasoning effort** when the model offers it. Send a message, or select **Stop** while the reply streams. Open the run details to inspect the saved settings, timing, token use, and cost.

The **Steps** list in run details shows each recorded step in order. A CSV artifact run starts with a model request, then runs Python and requests HTML. A retry that reuses saved JSON shows only the HTML step. Each step has a status and a duration when available. The model steps show their own token use and cost. Open the same run after reload to inspect its saved steps. An unexpected restart can leave the last step with an unavailable duration.

Expand **Python details** under **Python execution** to read the saved program and its computed JSON. A run can have code without a JSON result, for example when Python fails or prints plain text. The artifact link in run details opens the version saved by that run.

If the latest turn fails, select **Retry failed turn**. The retry keeps the original message, instructions, and artifact target. It uses the model and reasoning effort in the composer. Each attempt has its own model run. When the HTML step fails after Python has saved valid JSON, the retry reuses that result and starts with the HTML step. Expand **Reused Python result** in its run details to inspect the saved data.

Time to first text measures the wait from the provider call to the first visible text. Clear Sky defaults to low reasoning effort for `gpt-6-luna`. [OpenAI reasoning guide](https://developers.openai.com/api/docs/guides/reasoning)

OpenAI receives the saved conversation messages and the system prompt for each live run. Clear Sky stores the accepted input and settings in PostgreSQL. Run logs include the run ID and outcome.

Costs for supported OpenAI models use verified Standard rates. Estimates include uncached input, cached input, billed cache writes, and output. They use long-context rates when applicable. Each estimate shows the rate source and date. The app shows missing usage or cost as **Unavailable**. [OpenAI pricing](https://developers.openai.com/api/docs/pricing)

## Use OpenRouter

Set `OPENROUTER_API_KEY` in `.env` and restart the API. Open the **Model** picker in Chat or in each Compare lane's settings. Search by model name, ID, or provider. Clear Sky uses the provider shown for the model you select. `CLEAR_SKY_PROVIDER` sets the default for new conversations. [OpenRouter account model list](https://openrouter.ai/docs/api/api-reference/models/list-models-filtered-by-user-provider-preferences-privacy-settings-and-guardrails)

The API keeps each provider's list in memory for five minutes. Refresh the page to open the picker with the current list. If a refresh fails, the picker shows the last successful list when available.

OpenRouter streams text replies and reports token use and cost when available. Models marked **Tools** can create or revise HTML artifacts and analyze CSV files. Search for `openrouter tools` to find them. Clear Sky uses models that advertise function calling and named tool selection. [OpenRouter tool calling](https://openrouter.ai/docs/guides/features/tool-calling)

OpenRouter receives the saved text messages and system prompt. It receives saved HTML when a run revises an artifact. CSV analysis runs in local Docker and keeps the file local. OpenRouter receives the computed JSON for a CSV summary or HTML artifact.

## Use SubQ

Set `SUBQ_API_KEY` in `.env`. Apply the database migrations and restart the API. Select `subq-savant-latest` in the **Model** picker in Chat or Compare. Savant can analyze CSVs and generate interactive HTML and downloadable files. [SubQ models](https://docs.subq.ai/using-the-api/models/)

## Add a model provider

1. Set `CLEAR_SKY_OWNER_USERNAME` to your existing Clear Sky username in `.env`.
2. Generate a key from `apps/api` with the command below. Save it as `CLEAR_SKY_PROVIDER_ENCRYPTION_KEY` in `.env`.
3. Add trusted provider DNS names to `CLEAR_SKY_PROVIDER_HOSTS`, separated by commas. Clear Sky already allows `api.subq.ai`.
4. Apply the database migration and restart the API. Sign in with the owner account.
5. Open **Model providers** near your account and select **Add provider**.
6. Enter the provider name, HTTPS base URL, and API key. Select **Test connection** to load models.
7. Select the models to show in the picker. If discovery is unavailable, enter a model ID and select **Add model**.
8. Select **Save provider**. Open Chat or Compare and select a model from the new provider.

```sh
uv run --locked python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
uv run --locked --env-file ../../.env alembic upgrade head
```

Use a provider that supports streaming OpenAI Chat Completions. The base URL includes any API prefix, such as `/v1`. **Test connection** calls the model list endpoint. A successful list request checks the connection and key. Send a chat message to verify the selected model.

Enable providers to share their models with invited accounts. Existing daily request limits apply. Select **Edit** to replace a key, change the model list, or disable a provider. Saved changes apply to new runs. Clear Sky encrypts saved keys in PostgreSQL. Keep the encryption key with the deployment secrets so you can restore access.

Select **Tools** beside a custom model that supports streamed function calls. You can enable tools for an existing connection under **Edit**. The Chat and Compare model picker marks which models can use tools.

These providers use automatic tool choice. When a workflow requires a specific tool, Clear Sky offers that tool and checks that the model called it. CSV analysis and file generation run in the existing Docker sandboxes. The CSV attachment stays local. A summary or dashboard step can send computed results to the selected provider. Each provider request uses the account's daily allowance. [SubQ function calling](https://docs.subq.ai/using-the-api/function-calling/)

## Compare two agents

Open **Compare agents** in the sidebar or beside the sidebar toggle. Set the model, system prompt, and reasoning effort for each lane. Use the shared composer to send a prompt to both agents. On a narrow screen, use **Agent A** and **Agent B** to switch lanes.

Both lanes accept the same prompt and run in parallel. Each agent uses its own provider and conversation history. When both providers can analyze CSV files, attach one file to give it to both agents.

Each lane shows its own reply, timing, and available cost. Use a lane’s **Stop** button to stop that reply, or select **Stop both**. Open an artifact card and use the agent buttons to switch between the artifacts from that turn.

Compare shows the error under the failed lane. After both lanes finish, use **Retry Agent A** or **Retry Agent B** on that lane's latest failed turn. The retry uses the original provider, model, and settings. The other lane keeps its reply.

Open **Saved comparisons** to resume both lanes and restore their last run settings. The regular conversation sidebar lists standalone chats.

## Analyze a CSV

Start local Docker and download the sandbox image once.

```sh
docker pull python@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89
```

Select **Attach CSV**, choose a UTF-8 file with a header, and send a question about its data. Each conversation accepts one CSV up to 256 KiB. Follow-up messages can use the saved file. Start a new conversation to use a different file.

OpenAI and OpenRouter models with tool support can write Python to answer the question. For example, ask the agent to sum the `amount` column. The deterministic provider counts data rows.

Clear Sky sends the file to a local container with network access disabled. The sandbox includes the Python standard library. It has a 12-second time limit and a 16 KiB limit for printed output. [Docker none network driver](https://docs.docker.com/engine/network/drivers/none/)

Python computes the data. A second request sends the computed JSON to the model so it can explain the findings in chat. A successful remote CSV answer uses two provider requests. Open the run details to see the Python code, computed JSON, token use, and cost. If the summary request fails, select **Retry failed turn** to reuse the saved result.

### Generate a downloadable CSV

Start the same local Docker sandbox. In Chat or Compare, ask **Generate a sample CSV of products and prices**. To export data from an attachment, attach a CSV and ask **Export the totals by region as CSV**. Use a model that supports tools. The deterministic model saves sample rows or copies the attached rows for local testing.

Select **Download CSV** on the reply. The file stays with the conversation and remains available after you reopen it. Each completed lane in Compare has its own download.

Clear Sky saves one UTF-8 CSV up to 256 KiB per run. The file must have a header and a fixed number of columns. The sandbox reads an attached CSV locally. If validation fails, the model can make one more attempt within your daily request limit. **Activity** shows each attempt and any final error.

### Create an artifact from a CSV

Attach a CSV and ask for an interactive page based on its data. For example, ask **Total the amount by region and show it in an interactive HTML page with a region filter**. You can also refer to the saved CSV in a follow-up.

Clear Sky runs Python first. In OpenAI mode, it sends the computed JSON to OpenAI in a second request to create the HTML. The CSV file stays local. Clear Sky embeds the computed JSON in the saved page. The page uses the same preview controls as other artifacts. Run details include token use and cost from both requests. If one request has no figures, Clear Sky labels known amounts as **partial**.

With the deterministic provider, attach a CSV and send **Create an interactive CSV row count**. Select **Show row count** in the preview.

## Generate an Excel workbook

With Docker running, build the Excel sandbox once from the repository root.

```sh
docker build -t clear-sky-xlsx:2 apps/api/sandbox/xlsx
```

In Chat or Compare, select a model that supports tools. Ask **Generate a sample Excel workbook with a chart**. Or attach a CSV and ask **Build an Excel workbook with a data sheet, regional totals, and a chart**. Select **Download Excel** on the reply. The file stays available when you reopen the conversation.

The model can use XlsxWriter to create editable worksheets, formulas, charts, and formatting. The sandbox reads any attached CSV locally. Clear Sky saves one workbook up to 2 MiB per run. Use formulas that read from the workbook. Clear Sky rejects macros, external links, and embedded files. The deterministic model supplies a sample or a basic summary of the attached rows. [XlsxWriter documentation](https://xlsxwriter.readthedocs.io/)

## Generate a Word document

With Docker running, build the Word sandbox once from the repository root.

```sh
docker build -t clear-sky-docx:1 apps/api/sandbox/docx
```

In Chat or Compare, select a model that supports tools. Ask **Generate a Word report with headings, a table, and a chart**. To use your data, attach a CSV and describe the report you want. Select **Download Word** on the reply. The `.docx` stays available after you reopen the conversation.

The model can use editable Word headings, paragraphs, and tables. It can draw charts and diagrams locally and embed them as images. The sandbox reads any attached CSV locally. Clear Sky saves one Word file up to 4 MiB per run. The deterministic model makes a sample report or a basic summary of attached rows. [python-docx quickstart](https://python-docx.readthedocs.io/en/latest/user/quickstart.html)

## Generate a PDF report

With Docker running, build the PDF sandbox once from the repository root.

```sh
docker build -t clear-sky-pdf:1 apps/api/sandbox/pdf
```

In Chat or Compare, select a model that supports tools. Ask **Generate a PDF report with a summary, chart, and numbered appendix**. Attach a CSV to use your own data. Select **Download PDF** on the reply. The PDF stays available after you reopen the conversation.

The model writes HTML and print CSS. WeasyPrint renders the pages in the local sandbox, and Clear Sky checks page count and dimensions before saving. Images and styles use embedded data. A report can have up to 40 pages and use up to 4 MiB. [WeasyPrint first steps](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html)

## Generate a PowerPoint presentation

With Docker running, build the PowerPoint sandbox once from the repository root.

```sh
docker build -f apps/api/sandbox/pptx/Dockerfile -t clear-sky-pptx:1 apps/api
```

In Chat or Compare, select a model that supports tools. Ask **Generate a PowerPoint presentation with a data summary, a chart, and a source table**. Attach a CSV to use your own data. Select **Download PowerPoint** on the reply. The `.pptx` stays available after you reopen the conversation.

The model can make editable slide text, shapes, tables, and charts. It can also embed images that it makes in the sandbox. Clear Sky renders each slide locally to check for clipped text. A presentation can have up to 20 slides and use up to 4 MiB. [python-pptx quickstart](https://python-pptx.readthedocs.io/en/latest/user/quickstart.html)

## Create an HTML artifact

Ask for an interactive page in a conversation. For the deterministic provider, use **Create an interactive sales dashboard**. Clear Sky reports when the tool starts. After the save, the artifact workspace opens with the preview. Change the **Region** filter to use the dashboard.

The agent starts with a small sample dataset when no data is supplied. If an artifact reaches the output limit, ask for a smaller page in a follow-up.

Use **Artifacts** to reopen the workspace beside the conversation. On a narrow screen, close the preview to return to the conversation. Use the selectors to switch artifacts or versions. Select **HTML source** to read the saved markup or **Download HTML** to save a file. Open a preview from a reply to see the version that reply produced.

In OpenAI mode, the model can select the HTML creation tool and supply a title and document. The tool saves the version and completes the run with a reply that links to it. Clear Sky saves the reply and the artifact version in one database transaction.

The browser opens the HTML in a sandboxed iframe. The preview response also sets a sandbox policy for direct opens. The page can run scripts and use embedded data. The preview can load HTTPS scripts and stylesheets from approved hosts. The preview blocks data requests made with `fetch`, XMLHttpRequest, and WebSockets. This includes requests to approved library hosts. [Preview architecture decision](docs/adr/0001-isolate-artifact-previews.md)

### Configure library hosts

The preview includes `cdn.jsdelivr.net`, `cdnjs.cloudflare.com`, and `unpkg.com` by default.

To add a host, set `CLEAR_SKY_PREVIEW_EXTRA_LIBRARY_HOSTS` in `.env` and restart the API. Use a comma-separated list of dotted ASCII hostnames. Enter each host without a scheme, port, path, or wildcard.

```sh
CLEAR_SKY_PREVIEW_EXTRA_LIBRARY_HOSTS='assets.example.com,static.example.com'
```

Replace the example names with your library hosts. The app uses the same list in the preview policy and the OpenAI artifact tool instructions. Ask the agent to embed any data the page needs.

### Revise an artifact

For CSV, Excel, and HTML artifacts, name the artifact in a follow-up or select **Revise** on its latest card. For example, ask **Add a chart to sales.xlsx**. The agent uses the latest saved version and saves a new version in the same format. Earlier replies keep their original downloads. In Compare, you can select the revision target in each lane before you send the shared prompt.

CSV and Excel edits use the saved file in local Docker. The model receives the filename, version, and worksheet names. Excel edits use openpyxl. Excel recalculates formulas when you open a revised workbook. Try **Reverse the rows** on a CSV or **Add a chart** on a workbook with the deterministic model. [openpyxl documentation](https://openpyxl.readthedocs.io/en/stable/tutorial.html)

For HTML, you can also select **Revise latest** in the artifact workspace. The model receives the source HTML as context.

If a revision request could refer to several artifacts, the agent asks which one to change. Give its title or select **Revise** on the intended card.

With the deterministic provider, create the sales dashboard and send **Create an interactive calculator** in the same conversation. Send **Add a date filter to the dashboard**. Open version 2 and use the **Date** filter. The calculator and the original dashboard stay available.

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

Start Docker and download the sandbox image listed in [Analyze a CSV](#analyze-a-csv). From `apps/api`, use the migrated eval database and a new report directory.

```sh
uv run --locked python -m clear_sky.evals \
  --dataset ../../evals/csv-artifact-v1.jsonl \
  --output ../../eval-results/csv-artifact
```

The dataset includes quoted fields with a line break and a CSV with only a header. Each case supplies one attachment and the expected JSON. The scorer checks that Python runs before HTML creation and that the reply links to one saved artifact. It reads the embedded JSON in the saved HTML and compares it with the expected data.

The browser tests use the same fixtures. They open the saved page and verify that its button reveals the expected count.

Open `summary.md` for the check results. Inspect `csv_artifact_result` in `results.json` for the tool actions, artifact version ID, and expected and actual JSON. GitHub Actions runs this eval with the deterministic provider and Docker.

Add `--provider openai --max-spend-usd 0.15` to compare live configurations. The CLI reserves spend for both model requests. If the HTML request would exceed the limit, the eval keeps the analysis run details and marks the attempt **budget skipped**.

## Run the checks

The release record lists the clean setup checks and live eval results. [Release verification](docs/release-verification.md)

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

Set `TEST_CSV_SANDBOX=1` when you run the Python and browser suites to include checks that use local Docker.
Build the Excel sandbox image and set `TEST_XLSX_SANDBOX=1` to include the workbook checks in both suites.
Build the Word sandbox image and set `TEST_DOCX_SANDBOX=1` to include the Word checks in both suites.
Build the PDF sandbox image and set `TEST_PDF_SANDBOX=1` to include the PDF checks in both suites.
Build the PowerPoint sandbox image and set `TEST_PPTX_SANDBOX=1` to include the presentation checks in both suites.

## Conversation API

`POST /api/session` accepts a username and password and sets the session cookie. `GET /api/session` returns the signed-in account and its `is_owner` flag. `DELETE /api/session` revokes the session and clears the cookie. Send the matching `Origin` header on requests that change data.

`GET /api/usage` returns the signed-in account's `used`, `limit`, and `resets_at` values. Usage includes active reservations. Requests that exceed the allowance before a run starts return HTTP `429` with a `Retry-After` header. If a later model step reaches the limit, the stream reports a failed run with the quota message.

`GET /api/models` returns the default provider, its selectable models, and their reasoning options. The `groups` list describes the provider catalogs. Each group has a `provider_id`, a status, a `selectable` flag, a `tools_enabled` flag, and model entries. Check the model's `supports_tools` flag for artifact and CSV support.

The owner can list provider settings with `GET /api/provider-settings`, discover models with `POST /api/provider-settings/test`, and add a connection with `POST /api/provider-settings`. Use `PUT /api/provider-settings/{connection_id}` to edit a saved connection. Set `tool_models` to the selected model IDs that support streamed function calls. The API keeps the saved API key in edit requests that omit `api_key` and use the same base URL. Responses omit API keys.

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

`POST /api/comparisons/stream` accepts an optional comparison ID, one prompt, and two agent configurations in lane order. Each agent can specify its own `provider`, `model`, and `revision_artifact_id`. A revision target must belong to that lane. Both agents need CSV support to accept a shared file. The API saves both runs in one transaction. It sends a comparison event, then wraps reply events with a lane index of `0` or `1`. The two runs share a `comparison_turn_id`.

For a comparison run, send an empty JSON object to `POST /api/model-runs/{run_id}/retry`.

`GET /api/conversations/{conversation_id}/artifact-versions/{version_id}/preview` returns the saved HTML for that conversation and version. Message attachments contain the version ID, artifact ID, version number, title, and any download filename.

`GET /api/conversations/{conversation_id}/artifact-versions/{version_id}/source` returns the same document as plain text. The artifact workspace uses this endpoint for source and downloads.

`GET /api/conversations/{conversation_id}/artifact-versions/{version_id}/download` returns the saved CSV, XLSX, DOCX, PDF, or PPTX as a file attachment. The endpoint requires access to the conversation. The file stays with its reply. A PowerPoint export records a `pptx_generation` step and a `generate_pptx` tool action. Other file exports use the same naming pattern.
