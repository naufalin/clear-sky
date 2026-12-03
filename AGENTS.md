# Codebase General Rules

Favor clean, lean modules, easy to maintain, and explicit typed interfaces. Avoid premature abstractions and mock-only features that look complete.

## Stack

Python 3.12+, uv, ruff, FastAPI, Pydantic v2, SQLAlchemy 2/Alembic, Postgres, OpenAI models via Agents SDK or Responses API, React/Vite/TypeScript strict.


## Git commits

- Commit after each small, coherent, and tested implementation slice. Run relevant checks before committing; disclose skipped checks.
- Use imperative Conventional Commits, e.g. `feat(ingestion): add Docling parser`.


## Documentation

- Update relevant documentation when changes affect behavior, APIs, configuration, setup, database use, or design decisions.
- Update diagrams when the described flow changes.

## Communications

The following rules apply to all prose you write: docs, commit messages, PR descriptions, reports, and replies.

Follow ASD-STE100 Simplified Technical English for technical text:

- Use approved words only. Each word has one meaning.
- Use one word for one idea. Do not use two words for the same thing.
- Write short sentences. Use 20 words or less for instructions.
- Use active voice. Write "Turn the switch", not "The switch must be turned".
- Write short paragraphs. Keep one topic in each paragraph.
