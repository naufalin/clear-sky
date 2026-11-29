# 03. Create and preview an interactive HTML artifact

Status: ready-for-agent

## Parent

[Clear Sky PRD](../PRD.md)

User stories 8–12, 15.

## What to build

Ask the agent for an interactive HTML page. The agent calls the artifact tool to save the page and attach an artifact version to the conversation.

## Acceptance criteria

- [ ] Send a plain language request that causes a tool call through the shared agent. Verify the same flow with the deterministic fake provider.
- [ ] Open the saved artifact version from the message that produced it. Use a control that filters or sorts data embedded in the page.
- [ ] Reload the conversation and open the same saved artifact version from its message.
- [ ] Run the page in a sandboxed iframe with an opaque origin. Verify that generated scripts cannot read the app's conversation state.
- [ ] Show a tool failure in the conversation. Check that a failed tool call creates no completed attachment.

## Blocked by

- [Issue 02. Run and inspect a live model](02-run-and-inspect-live-model.md)
