# 07. Evaluate artifact creation and revision

Status: complete

## Parent

[Clear Sky PRD](../PRD.md)

User stories 18–20, 26, 30.

## What to build

Add a versioned eval case that creates a dashboard and a calculator, then revises the dashboard. Use the same agent and artifact tool as the browser.

## Acceptance criteria

- [x] From the eval CLI, create both artifacts in one conversation and request a date filter on the dashboard.
- [x] Score whether the dashboard gets exactly one new version and the calculator keeps its original version.
- [x] Check that the original messages still refer to their original versions and that those versions can be read.
- [x] Check that an unclear revision request produces a clarification before any new version is saved.
- [x] Include the artifact outcomes in the JSON results and readable summary. Run the case in CI with the deterministic fake provider.

## Blocked by

- [Issue 05. Revise the intended artifact and keep earlier versions](05-revise-artifacts-and-preserve-versions.md)
- [Issue 06. Run and compare baseline evals from the CLI](06-run-and-compare-baseline-evals.md)
