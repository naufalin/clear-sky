# Isolate interactive HTML previews

An HTML artifact can contain JavaScript from the agent or a library host. Run it in a sandboxed iframe with an opaque origin to separate it from the app's conversation data. Allow library loads from a local list of HTTPS hosts, with common CDNs included by default. The user can add hosts as needed. Block direct requests for live data.
