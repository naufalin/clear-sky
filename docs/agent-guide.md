# How the Clear Sky agent works

Read this guide if you want to follow the agent code from the message box to the saved reply. The examples assume you can read basic Python functions and dictionaries. The [Python reading guide](#python-reading-guide) explains the syntax you will see along the way.

## 1. Start with one chat message

Select an OpenAI or OpenRouter model and send **What is a binary search tree?** in Chat. You can trace the same path with the local deterministic model, which echoes the prompt.

| Step | What happens | Where to read |
| --- | --- | --- |
| 1. The browser sends the prompt | React sends the text, selected provider and model, and optional settings. A follow-up includes the conversation ID. | `send()` and `runStream()` in [main.tsx](../apps/web/src/main.tsx). |
| 2. FastAPI opens a run | `POST /api/conversations/stream` checks the session. `pending_turn()` calls `Conversations.begin()` before the response stream starts. | [main.py](../apps/api/clear_sky/main.py). |
| 3. Clear Sky prepares the model input | `prepare_turn()` gets the saved messages and checks the model and settings. It adds the latest user message to the input. It saves the user message and a run with status `running`. | [conversations.py](../apps/api/clear_sky/conversations.py). |
| 4. The provider streams an answer | The provider converts a `GenerationRequest` to the request format for its API. It turns incoming events into Clear Sky events. | [openai_provider.py](../apps/api/clear_sky/openai_provider.py), [openrouter_provider.py](../apps/api/clear_sky/openrouter_provider.py). |
| 5. The browser displays and keeps the reply | The browser adds each text fragment as it arrives. The server saves the completed reply and run details. The browser uses that saved reply at the end. | `Conversations.stream()` and `finish()` in [conversations.py](../apps/api/clear_sky/conversations.py). |

A **conversation** holds the history. A **turn** starts with a user message and ends with its outcome. A **run** records one attempt at that turn. A retry uses the same user message and creates another run.

A **provider** is the service that receives the model request, such as OpenAI or OpenRouter. A **model** is the selection sent to that service, such as `gpt-6-luna`. Read the provider and model together when you debug a run.

### What streaming means here

There are two streams. The model provider sends events to Python. FastAPI then sends Clear Sky events to the browser as **Server-Sent Events** (SSE). One message can arrive in several small pieces.

| Event sent to the browser | What it carries |
| --- | --- |
| `start` | The saved user message, conversation ID, and new run. |
| `delta` | A piece of reply text to append. |
| `run_steps` | The current ordered list of steps and their states. The activity timeline updates from this list. |
| `reasoning_summary` | The current summary text for a model step, if the provider supplies one. |
| `tool_started` | A progress action such as `analyze_csv`, `summarize_csv`, `create`, or `revise`. |
| `completed`, `failed`, `cancelled`, or `interrupted` | The final run record. A successful turn includes the saved assistant message. |

For example, two `delta` events with `"A binary"` and `" search tree"` build the visible text `"A binary search tree"`. The backend saves the final answer. The live fragments let you start reading while the run is active. [Event definitions](../apps/api/clear_sky/schemas.py), [browser stream reader](../apps/web/src/conversation.ts).

On a follow-up, `prepare_turn()` loads the saved chat messages from PostgreSQL again. This is how the provider receives the conversation history. The browser can also reload the history after you refresh the page. [Conversation service](../apps/api/clear_sky/conversations.py).

An owner can add OpenAI-compatible Chat Completions providers from **Model providers**. Clear Sky saves each connection and assigns it a stable provider ID. The app uses that ID to route chat runs and Compare lanes. Savant supports tools. The owner can enable tools for other custom models that stream function calls. [Provider setup](setup.md#add-a-model-provider), [Provider adapter](../apps/api/clear_sky/custom_chat_provider.py).

## 2. Understand what a tool call is

A **tool** is an action described to the model by the app. The description lists a name, instructions, and the JSON fields the model must supply. When the model selects a tool, it sends a **tool call** with that name and those fields.

Clear Sky decides which tools to offer. It checks the model's support, the attached file, and whether the user requested an artifact edit. The model can choose among tools it receives. The app can also require a specific tool. To export data, it selects the tool for the requested file format. A question about the data in a CSV uses `analyze_csv`. [Tool definitions and selection](../apps/api/clear_sky/agent_tools.py), [preparing a turn](../apps/api/clear_sky/conversations.py).

SubQ and custom providers use automatic tool choice. For a required tool, Clear Sky offers a single function and validates the returned call before execution. If the required call is absent or incomplete, the run reports the tool error. [SubQ function calling](https://docs.subq.ai/using-the-api/function-calling/), [Provider adapter](../apps/api/clear_sky/custom_chat_provider.py).

The composer has a **System prompt** field for your own instructions. Clear Sky also adds its own instructions for tool use. For example, changing the composer prompt affects your run. Changing `CSV_SUMMARY_INSTRUCTIONS` in the code affects the app's CSV summary step. [Tool messages](../apps/api/clear_sky/agent_tools.py), [OpenAI input](../apps/api/clear_sky/openai_provider.py), [OpenRouter input](../apps/api/clear_sky/openrouter_provider.py).

| Tool name sent to the model | Arguments from the model | What the app does |
| --- | --- | --- |
| `analyze_csv` | Python `code` and a `result_use` of `reply` or `artifact`. | Validates the arguments and runs the code against the attached CSV in local Docker. |
| `generate_csv` | A `filename` and Python `code`. | Runs the code in local Docker, validates the CSV, and saves a download. |
| `generate_xlsx` | A `filename` and Python `code`. | Runs XlsxWriter or openpyxl in Docker, validates the workbook, and saves a download. |
| `generate_docx` | A `filename` and Python `code`. | Runs python-docx and Pillow in Docker, validates the Word document, and saves a download. |
| `generate_pdf` | A `filename` and Python `code`. | Takes the HTML from the program, renders it with WeasyPrint, checks the pages, and saves a PDF. |
| `generate_pptx` | A `filename` and Python `code`. | Runs python-pptx in Docker, renders the slides for a layout check, and saves the editable presentation. |
| `create_html_artifact` | A `title` and an `html` document. | Checks the arguments, saves version 1, and opens the preview in the browser. |
| `revise_html_artifact` | An `artifact_id`, a `title`, and a complete revised `html` document. | Checks the target and saves a new version of that artifact. |

The app owns these actions. The model proposes arguments. For remote CSV runs, the server checks that it received one complete CSV call, then parses its arguments with Pydantic. The server also checks HTML tool arguments and the artifact target. There is one CSV execution before a summary or dashboard step. [CSV tool flow](../apps/api/clear_sky/agent_tools.py), [HTML tool handling](../apps/api/clear_sky/conversations.py).

### Where the agent loop lives

The useful pattern is **ask the model → execute the action → return the result → finish**. This is the part of the agent flow that resembles ReAct. In Clear Sky, `run_tools()` implements the tool sequence in Python. The program follows a defined path for each tool. For a text-only answer, the first call can finish the run. For a CSV summary, the app makes a second call with the result and an empty tool list. [Agent control flow](../apps/api/clear_sky/agent_tools.py).

### How a run calls an MCP server

The owner configures a server and selects the tools it can offer. Chat and each Compare lane follow the same steps. The model sees the tool names, descriptions, and argument schemas. Clear Sky accepts one call to a selected tool and checks the arguments against its schema. The backend connects to the server over HTTPS with Streamable HTTP. Docker is only used for the separate local tools.

```mermaid
sequenceDiagram
    participant UI as Chat or Compare lane
    participant API as Clear Sky API
    participant Model
    participant MCP as MCP server
    UI->>API: Send a message with a selected server
    API->>Model: Offer the reviewed tools
    Model-->>API: Propose a tool call
    API->>MCP: Send validated arguments
    MCP-->>API: Return tool result
    API->>Model: Request a reply with the tool result
    Model-->>API: Stream reply
    API-->>UI: Stream reply
```

The second model request treats the server output as untrusted data and offers zero tools. Activity saves the server, tool, status, and duration. A retry can call the tool again. [MCP setup](setup.md#connect-an-mcp-server), [MCP client](../apps/api/clear_sky/mcp_client.py), [tool flow](../apps/api/clear_sky/agent_tools.py).

### How a file becomes a download

The model writes a Python program. The sandbox gives it access to the attached file at `/tmp/input.csv` when one is present. For a CSV or Excel revision, the sandbox gets the latest saved file at `/tmp/source.csv` or `/tmp/source.xlsx`. The program writes `/tmp/output.csv`, `/tmp/output.xlsx`, or `/tmp/output.docx`. The Excel image includes XlsxWriter and openpyxl. The Word image includes python-docx for the document and Pillow for images.

For a PDF, the program writes `/tmp/report.html`. The sandbox renders that HTML with print CSS and reopens the PDF to check its pages. The renderer accepts embedded assets. The sandbox returns the PDF to Clear Sky for saving. [PDF tool](../apps/api/clear_sky/pdf_export.py), [PDF renderer](../apps/api/sandbox/pdf/render_pdf.py)

For a presentation, the program writes `/tmp/output.pptx`. The sandbox checks the file and uses LibreOffice to render each slide. It checks the slide count, dimensions, and text in the rendered pages. The sandbox returns the original editable PowerPoint file. [PowerPoint tool](../apps/api/clear_sky/pptx_export.py), [Slide check](../apps/api/sandbox/pptx/check_pptx.py)

Clear Sky checks the output and saves it in the same database transaction as the reply. A revision adds a version to the selected artifact. Earlier versions keep their downloads. During a correction, Clear Sky sends the validation error to the model. The files stay in Clear Sky. [CSV validation](../apps/api/clear_sky/csv_export.py), [Excel validation](../apps/api/clear_sky/xlsx_export.py), [Word validation](../apps/api/clear_sky/docx_export.py), [artifact storage](../apps/api/clear_sky/conversations.py).

```mermaid
flowchart LR
  Request[User asks for a new file or revision] --> Model[Model writes Python]
  Model --> Sandbox[Sandbox reads input and writes the output]
  Sandbox -->|PDF report| Render[Render HTML and check pages]
  Sandbox -->|PowerPoint| Slides[Validate the presentation and check rendered slides]
  Sandbox -->|Other file| Check[Validate the file]
  Render --> Check
  Slides -->|Valid| Saved
  Slides -->|First correctable error| Repair
  Slides -->|Final error| Failed
  Check -->|Valid| Saved[Save the reply and artifact version]
  Check -->|First correctable error| Repair[Model writes corrected Python]
  Repair --> Sandbox
  Check -->|Final error| Failed[Save failed run]
```

## 3. Follow one CSV analysis

Use this sample file, `sales.csv`, and ask **What is the total amount in this CSV?**

```csv
region,amount
East,17
West,25
```

On a remote model with CSV support, a successful run has these steps:

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as Clear Sky API
    participant M as Model provider
    participant P as Local Python
    B->>A: Question and CSV attachment
    A-->>B: start
    A->>M: Question and CSV tool definition
    M-->>A: analyze_csv tool call
    A->>P: CSV file and generated Python
    P-->>A: Computed JSON
    Note over A: Save the Python result on the run
    A->>M: Question, computed JSON, and summary instructions
    M-->>A: Answer text
    A-->>B: delta events, then completed
```

1. **Write the program.** The first model request has the chat messages and tool instructions. The model writes Python that can inspect headers and read rows in the local container.
2. **Compute the result.** `analyze_csv()` runs the program. For this example, a valid result is `{"total":42}`. `run_tools()` checks the JSON and records it with the code.
3. **Explain the result.** `stream_summary()` makes the second request to the same selected provider and model. `CSV_SUMMARY_INSTRUCTIONS` asks it to answer using the computed data. An answer could be “The total amount is 42.”

The prompt and chat history go to the provider. Clear Sky sends the file content to local Docker and sends the computed JSON for the summary. The computed output can contain values from the file. You can see that output and the generated code in **Python details**. [CSV sandbox](../apps/api/clear_sky/csv_analysis.py), [summary instructions and request](../apps/api/clear_sky/agent_tools.py), [Python details panel](../apps/web/src/PythonRunDetails.tsx).

For an open-ended question such as **Highlight the main findings**, the first prompt asks the model to compute useful totals, comparisons, and relevant data quality issues. The summary only has the results that the program printed. If the program returns only row counts, the summary has little evidence for deeper claims. Read the saved JSON first when a summary feels shallow. [CSV tool prompt](../apps/api/clear_sky/agent_tools.py).

### Why the sandbox exists

The model writes code, so Clear Sky runs that code inside a separate local Docker container. The program gets the CSV at `/tmp/input.csv` and can use Python's standard library. The container disables network access. The generated program runs as an unprivileged user. The app limits execution time to 12 seconds and captured output to 16 KiB. It cleans up the container after the run. [Sandbox implementation](../apps/api/clear_sky/csv_analysis.py).

This sandbox is for CSV analysis. The separate browser sandbox below is for HTML previews.

## 4. Follow an HTML artifact

An **artifact** is the saved interactive page. An **artifact version** is one saved revision of that page. Each version links to the assistant message that produced it. [Database records](../apps/api/clear_sky/models.py).

- **Create a page.** Ask for an interactive calculator. The model can send `create_html_artifact` with a title and the page content. The server saves the assistant message and version 1 in the same database transaction. [Artifact save](../apps/api/clear_sky/conversations.py).
- **Use a CSV in a page.** Ask for the sales totals in an interactive HTML page. Python first computes the data. The next model request asks for the HTML and a marker for the JSON. `bind_csv_result()` inserts the computed JSON at that marker. The page's JavaScript reads it locally. [CSV artifact flow](../apps/api/clear_sky/agent_tools.py), [embedding the result](../apps/api/clear_sky/artifact_tool.py).
- **Revise a page.** Select **Revise** or name the artifact in your message. Clear Sky supplies the selected version's HTML and checks the target on save. A successful edit creates another version. If more than one artifact could match, the app can ask you to choose. [Target selection](../apps/api/clear_sky/artifact_tool.py), [revision checks](../apps/api/clear_sky/conversations.py).

The browser runs the page in a sandboxed iframe. The server sets a Content Security Policy on the preview response. This policy permits scripts and stylesheets from approved hosts and blocks scripted network requests. The source view and download use a separate plain-text endpoint. [Preview design decision](adr/0001-isolate-artifact-previews.md), [iframe](../apps/web/src/ArtifactWorkspace.tsx), [server preview policy](../apps/api/clear_sky/main.py).

## 5. Know which provider code to read

All three providers implement the `GenerationProvider` interface. That interface lets the conversation service work with a common set of events. Provider-specific code handles the API details. [Provider interface](../apps/api/clear_sky/generation.py).

| Provider | How it works in Clear Sky | Where to start |
| --- | --- | --- |
| OpenAI | Uses the Responses API. `stream_response()` reads text and function-call events. For a new CSV dashboard, the next request includes the tool response linked to the original tool call. | [openai_provider.py](../apps/api/clear_sky/openai_provider.py). |
| OpenRouter | Uses Chat Completions. It joins tool-call arguments as fragments arrive. For a CSV dashboard, it sends a new request with the computed data in the messages. | [openrouter_provider.py](../apps/api/clear_sky/openrouter_provider.py). |
| Deterministic | Uses local code for predictable replies and demo artifacts. Its CSV path runs a fixed row-count program. It uses zero remote model requests. | `DeterministicProvider` in [generation.py](../apps/api/clear_sky/generation.py). |

Both remote providers use `run_tools()` for the CSV flow. When the result is a text summary, both build fresh model inputs with the computed data. [Shared tool flow](../apps/api/clear_sky/agent_tools.py).

OpenAI and OpenRouter can send a **Reasoning summary** during a model request. Clear Sky assembles the provider's summary events, shows the text in **Activity**, and saves it with that step. OpenRouter requests a concise summary for models that advertise reasoning support. Its stream reader uses only entries with the type `reasoning.summary`. The final answer comes through its own text events and becomes the assistant message. [OpenAI stream reader](../apps/api/clear_sky/openai_provider.py), [OpenRouter stream reader](../apps/api/clear_sky/openrouter_provider.py), [saving run steps](../apps/api/clear_sky/conversations.py).

The model picker gets its list from `GET /api/models`. Clear Sky can read catalogs from OpenAI and OpenRouter. It filters the OpenAI list to models it supports. For OpenRouter, the catalog's tool flags determine which models can use CSVs and artifacts. Read [model_discovery.py](../apps/api/clear_sky/model_discovery.py) when a model is missing or its attachment button is disabled. [OpenAI setup](setup.md#use-openai), [OpenRouter setup](setup.md#use-openrouter).

## 6. Read failures, retries, and usage

Open **Activity** above the reply to see where the work stopped. Each Compare lane has its own timeline. Open the run details to inspect the Python code, computed JSON, and metrics. These are the common step sequences for successful remote runs:

| User request | Saved steps | Remote requests |
| --- | --- | --- |
| Plain chat or a new HTML page without a CSV | `model_request` | 1 |
| Analyze a CSV in chat | `model_request` → `python_execution` → `summary_request` | 2 |
| Create a new HTML page from a CSV | `model_request` → `python_execution` → `html_request` | 2 |
| Retry a failed CSV summary with saved JSON | `summary_request` | 1 |
| Search with an MCP tool in Chat or one Compare lane | `model_request` → `mcp_tool` → `mcp_summary_request` | 2 |

Start with the last recorded step. If `python_execution` failed, check the tool error for a Docker, timeout, or output issue. If the summary or HTML call failed after Python saved valid JSON, the latest failed turn can reuse it. `csv_retry_result()` detects this case. Run settings record the original result's run ID as `csv_result_run_id`. [Retry logic](../apps/api/clear_sky/conversations.py), [run details UI](../apps/web/src/ModelRunDetails.tsx).

The daily allowance counts provider requests. Clear Sky reserves the first request while it accepts the turn. It charges additional remote steps before dispatch. Local Python uses zero slots. Token counts and dollar costs are separate run metrics. [Quota implementation](../apps/api/clear_sky/request_quota.py), [usage guide](setup.md#set-daily-request-limits).

**Time to first text** measures how long the backend waits before it sends the first text fragment. A CSV answer can spend this time on the model's tool call, local Python, and part of the summary request. The **Steps** list shows the time for each stage. [Timing and step records](../apps/api/clear_sky/conversations.py).

**Compare** sends one prompt to two independent conversations. It creates both runs together and streams them at the same time. Each lane can have different settings, history, and results. The stream labels events with a lane index. If a lane fails, you can retry that lane with its saved settings once both lanes finish. [Compare backend](../apps/api/clear_sky/comparisons.py), [Compare page](../apps/web/src/ComparePage.tsx).

## Python reading guide

Read these patterns in the files above. You can come back to the type details after you understand the path of a request.

| Python you will see | How to read it here |
| --- | --- |
| `async def` and `await` | An async function can pause while it waits for the database, model, or Docker. `await` gets the result of that work. |
| `yield event` and `async for event in stream` | `yield` gives one event to the caller. `async for` waits for each event. Together they let Clear Sky stream the reply. |
| `AsyncGenerator[ReplyEvent, None]` | The first type is what the function yields. The second is the type of values the caller can send back into it. Here that type is `None`. |
| `async with` | Enter and exit a resource scope. A database transaction can commit at the end or roll back if the block raises an error. |
| `@asynccontextmanager` | Adapts an async generator for use with `async with`. In `measure_step()`, setup happens before `yield`. The block inside `async with` does the work. On normal exit, the code after `yield` records the result. |
| `async with aclosing(stream)` | Closes the async generator on exit. This also lets it run cleanup if the loop stops early. |
| `@dataclass(frozen=True)` and `replace(request, ...)` | The data class groups fields together. `replace()` makes a new instance with selected fields changed. The tool flow uses this to add a CSV continuation to the request. |
| `BaseModel` and `model_validate_json()` | Pydantic checks data at runtime. The app uses it to check API input and JSON tool arguments. |
| `str \| None`, `Literal["user", "assistant"]` | The first means a string or `None`. The second limits the allowed values to the two strings shown. |
| `run_tools[Options]` | `Options` is a placeholder for the provider's request type. The same tool function works with OpenAI and OpenRouter request types. |

For more detail, read the Python references on [async generators](https://docs.python.org/3.12/reference/expressions.html#asynchronous-generator-functions), [async context managers](https://docs.python.org/3.12/library/contextlib.html#contextlib.asynccontextmanager), and [copying a data class with changes](https://docs.python.org/3.12/library/dataclasses.html#dataclasses.replace). See `GenerationRequest.measure_step()` for these patterns in [generation.py](../apps/api/clear_sky/generation.py).

### A small example you can run

This uses the same streaming pattern as Clear Sky, with two sample text fragments.

```python
import asyncio
from collections.abc import AsyncGenerator


async def reply_chunks() -> AsyncGenerator[str, None]:
    yield "The total"
    yield " is 42."


async def main() -> None:
    reply = ""
    async for chunk in reply_chunks():
        reply += chunk
        print(reply)


asyncio.run(main())
```

The first line prints `The total`. The second prints `The total is 42.` In Clear Sky, React does the appending after it receives each `delta` from the API. [Browser event handling](../apps/web/src/main.tsx).

## Practice reading the code

1. Open `Conversations.prepare_turn()`. Find the code that adds the current prompt to the saved history.
2. Open `run_tools()`. Follow the path from `CsvToolInput` to `analyze_csv()`. Find where it selects a summary or an artifact.
3. Read the test `test_csv_analysis_streams_a_summary_and_records_both_requests`. Look at what it checks on the two outgoing requests.

Run that test from `apps/api`. It supplies example provider events and a fixed Python output, so it uses zero remote requests.

```sh
uv run --locked python -m unittest \
  tests.test_openai_provider.OpenAIProviderTests.test_csv_analysis_streams_a_summary_and_records_both_requests
```

<details>
<summary>Check your reading</summary>

- `prepare_turn()` makes `PromptMessage` objects from the history and appends the user prompt in `GenerationRequest.messages`.
- `run_tools()` checks the JSON arguments, runs Python, then uses `make_artifact` to choose `stream_csv_artifact()` or `stream_csv_summary()`.
- The test checks that the first request offers the CSV tool. It checks that the second request has empty tools and includes the computed JSON. It also checks the three recorded steps and combined usage.

</details>

Ask about a specific function or line if you get stuck. Include the name and say what you expected it to do. [Walkthrough test](../apps/api/tests/test_openai_provider.py).
