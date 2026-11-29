# 04. Load libraries from configurable HTTPS hosts

Status: ready-for-agent

## Parent

[Clear Sky PRD](../PRD.md)

User stories 13–15.

## What to build

Open a saved artifact that uses a hosted library. Let the local user configure the HTTPS hosts that the preview can use.

## Acceptance criteria

- [ ] Load a library from a default CDN in the sandboxed preview. Verify that a page control that uses the library works.
- [ ] Add an HTTPS host through local app configuration. Verify that the preview can load its library.
- [ ] Verify that the preview blocks a library load from an unlisted host and blocks direct scripted requests for live data.
- [ ] Check that a preview with a loaded library still cannot read the app's conversation state.

## Blocked by

- [Issue 03. Create and preview an interactive HTML artifact](03-create-and-preview-html-artifact.md)
