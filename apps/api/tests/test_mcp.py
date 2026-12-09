import unittest

import httpx2

from clear_sky.mcp_client import LEARN_ENDPOINT, McpClient, McpFailure, endpoint
from tests.mcp_fixture import LEARN_QUERY, LEARN_SOURCE, LEARN_TOOL, MCP_TEST_TOKEN, learn_response


class McpEndpointTests(unittest.TestCase):
    def test_checks_the_exact_approved_https_endpoint(self) -> None:
        allowed = "https://example.test/mcp"
        self.assertEqual(endpoint(allowed, {allowed}), allowed)
        for value in (
            "http://example.test/mcp",
            "https://example.test/admin",
            "https://localhost/mcp",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                endpoint(value, {allowed})


class McpClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_and_call_use_bearer_and_validate_arguments(self) -> None:
        requests: list[httpx2.Request] = []

        def respond(request: httpx2.Request) -> httpx2.Response:
            self.assertEqual(request.headers.get("Authorization"), f"Bearer {MCP_TEST_TOKEN}")
            self.assertNotIn("Cookie", request.headers)
            requests.append(request)
            return learn_response(request)

        client = McpClient(httpx2.MockTransport(respond))
        tools = await client.list_tools(LEARN_ENDPOINT, MCP_TEST_TOKEN)
        self.assertEqual([tool.name for tool in tools], [LEARN_TOOL, "unselected_tool"])
        count = len(requests)
        with self.assertRaisesRegex(McpFailure, "invalid arguments"):
            await client.call(LEARN_ENDPOINT, MCP_TEST_TOKEN, tools[0], {"query": 42})
        self.assertEqual(len(requests), count)

        result = await client.call(LEARN_ENDPOINT, MCP_TEST_TOKEN, tools[0], {"query": LEARN_QUERY})
        self.assertIn(LEARN_SOURCE, result)

    async def test_discovery_does_not_follow_redirects(self) -> None:
        urls: list[str] = []

        def redirect(request: httpx2.Request) -> httpx2.Response:
            urls.append(str(request.url))
            return httpx2.Response(307, headers={"location": "https://unapproved.example/mcp"})

        client = McpClient(httpx2.MockTransport(redirect))
        with self.assertRaisesRegex(McpFailure, "Could not list MCP tools"):
            await client.list_tools(LEARN_ENDPOINT, MCP_TEST_TOKEN)
        self.assertEqual(set(urls), {LEARN_ENDPOINT})
