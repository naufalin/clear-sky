# 05. Revise the intended artifact and keep earlier versions

Status: ready-for-agent

## Parent

[Clear Sky PRD](../PRD.md)

User stories 16–21.

## What to build

Create several artifacts in one conversation. Ask for a change to one artifact and save the revision as a new version of that artifact.

## Acceptance criteria

- [ ] Create a dashboard and a calculator with distinct artifact identities in one conversation.
- [ ] Ask for a date filter on the dashboard. Verify that the new dashboard version has a working filter and that the calculator remains at its original version.
- [ ] Reload the conversation. Open both original versions and the new dashboard version from the messages that produced them.
- [ ] Ask for a revision without naming the target when both artifacts are plausible. Ask which artifact to change before saving a version.
- [ ] Reject a revision target from another conversation. If a revision fails, keep the earlier versions available.

## Blocked by

- [Issue 03. Create and preview an interactive HTML artifact](03-create-and-preview-html-artifact.md)
