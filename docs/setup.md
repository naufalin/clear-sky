# Setup and usage

Use the [quick start](../README.md#quick-start) to install Clear Sky and send a message. The sections below cover account management, remote providers, and the optional Docker tools.

## Local configuration

Copy [`.env.example`](../.env.example) to `.env` in the repo root. Set `DATABASE_URL` for your PostgreSQL server. Run one API instance per database. Environment variables already set in your terminal take precedence over `.env`. If the API starts with an old provider, run `unset CLEAR_SKY_PROVIDER` and restart it.

## Set up local accounts

Run these commands from `apps/api`. Apply the latest migration before you create an account.

```sh
uv sync --locked
uv run --locked --env-file ../../.env alembic upgrade head
uv run --locked --env-file ../../.env python -m clear_sky.accounts create owner
```

Choose your own username in place of `owner`. Use 3 to 64 letters, digits, dots, underscores, or hyphens. Start with a letter or digit. The command uses lowercase usernames. Enter a password of 6 to 256 characters when prompted.

Set `CLEAR_SKY_OWNER_USERNAME` to the account that can manage [model providers](#add-a-model-provider).

To recover conversations created before sign-in was added, run `uv run --locked --env-file ../../.env python -m clear_sky.accounts claim-history owner`. This assigns the unowned conversations, comparison lanes, and their artifacts to the account.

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

Each remote provider request uses one slot. Each Compare lane uses the slots for its own calls. Retries, CSV summaries, and extra HTML requests also use slots. The local deterministic provider and local Python steps use zero slots. The allowance resets at midnight UTC. Set an allowance of `0` to pause remote requests for an account.

Clear Sky reserves the first request slot for each lane together. It releases a slot if the run stops before it uses that reservation. Provider attempts count once Clear Sky starts the call, including provider errors. If the limit stops the CSV summary or HTML request, retry after the reset to reuse the saved data.

## Model providers

### Use OpenAI

In `.env`, uncomment `OPENAI_API_KEY` and set it to your key. Set `CLEAR_SKY_PROVIDER=openai`. Restart the API with the [quick start command](../README.md#quick-start) and refresh the web app.

Leave `OPENAI_MODELS` unset or blank to discover models from your OpenAI project. Clear Sky shows models with known support for its Responses API tools. It selects GPT-6 Luna first when available. [OpenAI model list](https://developers.openai.com/api/reference/resources/models/methods/list)

To override discovery, set `OPENAI_MODELS` to at least two model IDs. Put your default model first. Use models that your OpenAI project can call with Responses API function calling. Use `CLEAR_SKY_PROVIDER=deterministic` to switch to local replies.

Choose a model and open **System prompt** to edit the instructions. Select **Reasoning effort** when the model offers it. Send a message, or select **Stop** while the reply streams. Open the run details to inspect the saved settings, timing, token use, and cost.

The **Steps** list in run details shows each recorded step in order. A CSV artifact run starts with a model request, then runs Python and requests HTML. A retry that reuses saved JSON shows only the HTML step. Each step has a status and a duration when available. The model steps show their own token use and cost. Open the same run after reload to inspect its saved steps. An unexpected restart can leave the last step with an unavailable duration.

Expand **Python details** under **Python execution** to read the saved program and its computed JSON. A run can have code without a JSON result, for example when Python fails or prints plain text. The artifact link in run details opens the version saved by that run.

If the latest turn fails, select **Retry failed turn**. The retry keeps the original message, instructions, and artifact target. It uses the model and reasoning effort in the composer. Each attempt has its own model run. When the HTML step fails after Python has saved valid JSON, the retry reuses that result and starts with the HTML step. Expand **Reused Python result** in its run details to inspect the saved data.

Time to first text measures the wait from the provider call to the first visible text. Clear Sky defaults to low reasoning effort for `gpt-6-luna`. [OpenAI reasoning guide](https://developers.openai.com/api/docs/guides/reasoning)

OpenAI receives the saved conversation messages and the system prompt for each live run. Clear Sky stores the accepted input and settings in PostgreSQL. Run logs include the run ID and outcome.

Costs for supported OpenAI models use verified Standard rates. Estimates include uncached input, cached input, billed cache writes, and output. They use long-context rates when applicable. Each estimate shows the rate source and date. The app shows missing usage or cost as **Unavailable**. [OpenAI pricing](https://developers.openai.com/api/docs/pricing)

### Use OpenRouter

Set `OPENROUTER_API_KEY` in `.env` and restart the API. Open the **Model** picker in Chat or in each Compare lane's settings. Search by model name, ID, or provider. Clear Sky uses the provider shown for the model you select. `CLEAR_SKY_PROVIDER` sets the default for new conversations. [OpenRouter account model list](https://openrouter.ai/docs/api/api-reference/models/list-models-filtered-by-user-provider-preferences-privacy-settings-and-guardrails)

The API keeps each provider's list in memory for five minutes. Refresh the page to open the picker with the current list. If a refresh fails, the picker shows the last successful list when available.

OpenRouter streams text replies and reports token use and cost when available. Models marked **Tools** can create or revise HTML artifacts and analyze CSV files. Search for `openrouter tools` to find them. Clear Sky uses models that advertise function calling and named tool selection. [OpenRouter tool calling](https://openrouter.ai/docs/guides/features/tool-calling)

OpenRouter receives the saved text messages and system prompt. It receives saved HTML when a run revises an artifact. CSV analysis runs in local Docker and keeps the file local. OpenRouter receives the computed JSON for a CSV summary or HTML artifact.

### Use SubQ

Set `SUBQ_API_KEY` in `.env` and restart the API. Select `subq-savant-latest` in the **Model** picker in Chat or Compare. Savant can analyze CSVs and generate interactive HTML and downloadable files. [SubQ models](https://docs.subq.ai/using-the-api/models/)

### Add a model provider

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

## Connect an MCP server

1. Set `CLEAR_SKY_OWNER_USERNAME` to your account in `.env`. Apply the database migration and restart the API.
2. Sign in as the owner. Open **MCP servers** next to your account and select **Add MCP server**.
3. Select **Use Microsoft Learn**. This sets the endpoint to `https://learn.microsoft.com/api/mcp`. Leave **Bearer token** blank.
4. Select **Test connection**. Select `microsoft_docs_search`, then select **Save server**.
5. In Chat, select a remote model that supports tools. In **Tools**, select **Microsoft Learn**.
6. Ask **How do I roll back an Azure App Service slot swap? Cite Microsoft Learn.** Open **Activity** to see the tool call.

For another server, add its exact HTTPS endpoint to `CLEAR_SKY_MCP_ENDPOINTS` in `.env`. Separate endpoints with commas. Restart the API. Use Streamable HTTP and select only tools you trust for read-only tasks. To save a bearer token, set `CLEAR_SKY_PROVIDER_ENCRYPTION_KEY` as described in [Add a model provider](#add-a-model-provider).

Clear Sky hides tools that the server marks as write or destructive tools. Review the remaining tools before you select them.

Chat starts with built-in tools. Select one MCP server per conversation. Clear Sky saves that choice with each run. Select **Tools · Built-in** to stop offering MCP tools on your next message.

A run can call one MCP tool. If the model proposes repeated calls to the same tool, Clear Sky uses the first call. Clear Sky sends the tool arguments to the server and sends its result to the selected model provider. The two model requests each use one slot from the daily allowance. The MCP call itself uses zero slots. **Activity** shows the server name, tool name, status, and duration. [Microsoft Learn MCP developer reference](https://learn.microsoft.com/en-us/training/support/mcp-developer-reference)

## Compare two agents

Open **Compare agents** in the sidebar or beside the sidebar toggle. Set the model, system prompt, and reasoning effort for each lane. Use the shared composer to send a prompt to both agents. On a narrow screen, use **Agent A** and **Agent B** to switch lanes.

Both lanes accept the same prompt and run in parallel. Each agent uses its own provider and conversation history. When both providers can analyze CSV files, attach one file to give it to both agents.

To use an MCP server, open **Settings** in the lane and select it under **MCP tools**. Use a remote model with tool support. Each lane can use a different server or keep **Built-in tools**. The lane header shows the selected server, and **Activity** shows its tool calls. [MCP setup](#connect-an-mcp-server)

Each lane shows its own reply, timing, and available cost. Use a lane’s **Stop** button to stop that reply, or select **Stop both**. Open an artifact card and use the agent buttons to switch between the artifacts from that turn.

Compare shows the error under the failed lane. After both lanes finish, use **Retry Agent A** or **Retry Agent B** on that lane's latest failed turn. The retry uses the original provider, model, and MCP server selection. The other lane keeps its reply.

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

The browser opens the HTML in a sandboxed iframe. The preview response also sets a sandbox policy for direct opens. The page can run scripts and use embedded data. The preview can load HTTPS scripts and stylesheets from approved hosts. The preview blocks data requests made with `fetch`, XMLHttpRequest, and WebSockets. This includes requests to approved library hosts. [Preview architecture decision](adr/0001-isolate-artifact-previews.md)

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

## Host Clear Sky

Serve the web app and `/api` under one HTTPS origin. Set `CLEAR_SKY_PUBLIC_ORIGIN` to that exact origin, such as `https://clear-sky.example.com`. This sets the allowed host and enables secure session cookies. If you use a reverse proxy, configure Uvicorn to trust forwarded client addresses from that proxy only.
