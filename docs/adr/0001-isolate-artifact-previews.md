# Isolate interactive HTML previews

An HTML artifact can contain JavaScript from the agent or a library host. Run it in a sandboxed iframe with an opaque origin to separate it from the app's conversation data. Allow scripts and stylesheets from exact HTTPS hostnames. Include common CDNs by default. The user can add hosts in the API configuration. The same list guides the agent when it generates HTML. Block scripted data requests with the browser's `connect-src` policy.

The artifact workspace uses the sandboxed preview endpoint to run a saved version. It uses a separate plain-text endpoint for the source view and HTML download. Both endpoints look up the version within its conversation.
