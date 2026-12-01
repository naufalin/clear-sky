# Release verification

Verified `e539cae` on December 2, 2026 in a clean local checkout. The checks used Python 3.13, Node.js 24, PostgreSQL 18, and Chromium.

## Clean setup

- Installed the locked Python and Node.js dependencies.
- Applied the migrations to fresh databases and checked the schema.
- Started the API and web app with the settings template. Sent a message and reopened it from conversation history.
- Passed 30 Python tests, 21 browser tests, both type checks, and the web build.

## Live OpenAI checks

Each model ran each dataset once in a separate eval database. The eval CLI used concurrency 1.

| Dataset | GPT-6 Luna | GPT-5.4 mini | Spend limit | Total estimated cost |
| --- | ---: | ---: | ---: | ---: |
| Baseline | 5 of 5 | 5 of 5 | $0.15 | $0.00181270 |
| Artifact revision | 1 of 1 | 1 of 1 | $0.12 | $0.03365360 |

The first artifact eval reached the 4,096-token output limit on both models. After the tool began asking for compact pages, both models passed all eight artifact checks.

In Chromium, GPT-6 Luna created an interactive counter. The tool status appeared before the artifact saved. The conversation reopened from history. A revision added a working reset button. Version 1 still opened from its original message and retained its original controls.

The JSON and Markdown eval reports are in `eval-results/release-2026-12-02-e539cae/`. The same directory contains `browser-smoke.json`. The first eval reports are in `eval-results/release-2026-12-02-5760a9f/`. Git ignores both directories.
