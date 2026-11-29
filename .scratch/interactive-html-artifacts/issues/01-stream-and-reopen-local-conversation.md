# 01. Stream and reopen a local conversation

Status: complete

## Parent

[Clear Sky PRD](../PRD.md)

User stories 1, 4–6, 30–31.

## What to build

Start the local playground and send a message from the browser. Use a deterministic fake provider to stream a reply. Save the conversation so the user can reload it and send a follow-up.

## Acceptance criteria

- [x] Start the app on the local machine with FastAPI, React, and PostgreSQL. Apply the initial schema with Alembic.
- [x] Send a message in the browser. Display reply text before the model run ends.
- [x] Save the conversation, its messages, and the completed model run. Reopen the conversation after reload and show the same final text.
- [x] Send a follow-up after reload. Verify that the provider receives earlier messages as context and the reply uses them.
- [x] Use the real browser flow and database with the deterministic fake at the provider boundary. Verify streaming and reload without provider credentials.
- [x] Document local startup and test commands in the README.

## Blocked by

None. Can start immediately.
