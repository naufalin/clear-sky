import json

import httpx2

from clear_sky.mcp_client import LEARN_ENDPOINT

LEARN_TOOL = "microsoft_docs_search"
LEARN_QUERY = "App Service slot swap rollback"
LEARN_SOURCE = "https://learn.microsoft.com/azure/app-service/deploy-staging-slots"
MCP_TEST_TOKEN = "fixture-mcp-token"


def learn_response(
    request: httpx2.Request, *, query: str = LEARN_QUERY, tool_error: bool = False
) -> httpx2.Response:
    assert str(request.url) == LEARN_ENDPOINT
    body = json.loads(request.content)
    call_id = body.get("id")
    match body["method"]:
        case "server/discover":
            return httpx2.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": call_id,
                    "error": {"code": -32601, "message": "Method not found"},
                },
            )
        case "initialize":
            result = {
                "protocolVersion": "2025-11-25",
                "serverInfo": {"name": "Microsoft Learn fixture", "version": "1"},
                "capabilities": {"tools": {}},
            }
        case "notifications/initialized":
            return httpx2.Response(202)
        case "tools/list":
            result = {
                "tools": [
                    {
                        "name": LEARN_TOOL,
                        "description": "Search Microsoft Learn documentation.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {"query": {"type": "string"}},
                            "required": ["query"],
                            "additionalProperties": False,
                        },
                    },
                    {
                        "name": "unselected_tool",
                        "inputSchema": {"type": "object", "properties": {}},
                    },
                    {
                        "name": "write_tool",
                        "inputSchema": {"type": "object"},
                        "annotations": {"readOnlyHint": False, "destructiveHint": True},
                    },
                ]
            }
        case "tools/call":
            assert body["params"] == {"name": LEARN_TOOL, "arguments": {"query": query}}
            result = {
                "content": [{"type": "text", "text": "Swap the slots again. " + LEARN_SOURCE}]
            }
            if tool_error:
                result = {
                    "isError": True,
                    "content": [{"type": "text", "text": "Temporary search error."}],
                }
        case method:
            raise AssertionError(f"Unexpected MCP method {method}")
    return httpx2.Response(200, json={"jsonrpc": "2.0", "id": call_id, "result": result})
