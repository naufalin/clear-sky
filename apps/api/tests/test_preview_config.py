import os
import unittest
from unittest.mock import patch

from clear_sky.config import preview_library_hosts

ENVIRONMENT_KEY = "CLEAR_SKY_PREVIEW_EXTRA_LIBRARY_HOSTS"
DEFAULT_HOSTS = ("cdn.jsdelivr.net", "cdnjs.cloudflare.com", "unpkg.com")


class PreviewLibraryHostsTests(unittest.TestCase):
    def test_uses_common_cdns_by_default(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(preview_library_hosts(), DEFAULT_HOSTS)

    def test_appends_exact_hosts_and_normalizes_duplicates(self) -> None:
        with patch.dict(
            os.environ,
            {
                ENVIRONMENT_KEY: " Library-Assets.Example.Test , CDN.JSDELIVR.NET, ,static.example.test ",
            },
        ):
            self.assertEqual(
                preview_library_hosts(),
                (*DEFAULT_HOSTS, "library-assets.example.test", "static.example.test"),
            )

    def test_rejects_values_that_are_not_bare_hostnames(self) -> None:
        for value in (
            "https://assets.example.test",
            "assets.example.test:443",
            "assets.example.test/library.js",
            "*.example.test",
            "assets.example.test; connect-src https:",
            "assets.example.test\r\nX-Injected: yes",
        ):
            with (
                self.subTest(value=value),
                patch.dict(os.environ, {ENVIRONMENT_KEY: value}),
                self.assertRaisesRegex(ValueError, ENVIRONMENT_KEY),
            ):
                preview_library_hosts()
