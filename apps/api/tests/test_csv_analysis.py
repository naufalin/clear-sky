import asyncio
import json
import os
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from clear_sky.csv_analysis import (
    MAX_CSV_BYTES,
    CsvAnalysisError,
    CsvAttachment,
    CsvProgram,
    analyze_csv,
)

FILE = CsvAttachment(filename="sales.csv", content="region,amount\nEast,11\nWest,23\n")


class CsvAttachmentTests(unittest.TestCase):
    def test_accepts_utf8_csv_with_bom_and_quoted_fields(self) -> None:
        attachment = CsvAttachment(
            filename="Report.CSV", content='\ufeffcity,amount\n"Café, West",17\n'
        )
        self.assertEqual(attachment.size_bytes, len(attachment.content.encode("utf-8")))

    def test_rejects_invalid_name_content_and_size(self) -> None:
        for filename, content in (
            ("sales.txt", FILE.content),
            ("../sales.csv", FILE.content),
            ("sales.csv", "\x00"),
            ("sales.csv", 'amount\n"unterminated'),
            ("sales.csv", "column\n" + "é" * (MAX_CSV_BYTES // 2)),
        ):
            with self.subTest(filename=filename), self.assertRaises(ValidationError):
                CsvAttachment(filename=filename, content=content)


@unittest.skipUnless(
    os.environ.get("TEST_CSV_SANDBOX") == "1", "Requires local Docker and the CSV image."
)
class CsvSandboxTests(unittest.IsolatedAsyncioTestCase):
    async def test_reads_the_csv_without_network_or_host_credentials(self) -> None:
        with patch.dict(os.environ, {"CLEAR_SKY_TEST_SECRET": "host-only"}):
            result = await analyze_csv(
                FILE,
                CsvProgram(
                    code=(
                        "import csv, errno, json, os, socket\n"
                        "from pathlib import Path\n"
                        "with open('/tmp/input.csv', encoding='utf-8-sig') as f:\n"
                        "    total = sum(int(row['amount']) for row in csv.DictReader(f))\n"
                        "with socket.socket() as connection:\n"
                        "    connection.settimeout(1)\n"
                        "    route_error = errno.errorcode.get(connection.connect_ex(('192.0.2.1', 443)))\n"
                        "print(json.dumps([total, os.getuid(), route_error, "
                        "os.getenv('CLEAR_SKY_TEST_SECRET'), Path('/var/run/docker.sock').exists()]))"
                    )
                ),
            )
        self.assertEqual(json.loads(result), [34, 65534, "ENETUNREACH", None, False])

    async def test_bounds_execution_time_and_output(self) -> None:
        with patch("clear_sky.csv_analysis.CSV_TIMEOUT_SECONDS", 2):
            async with asyncio.timeout(9):
                with self.assertRaisesRegex(CsvAnalysisError, "timed out"):
                    await analyze_csv(FILE, CsvProgram(code="import time\ntime.sleep(30)"))
        async with asyncio.timeout(9):
            with self.assertRaisesRegex(CsvAnalysisError, "output exceeded"):
                await analyze_csv(FILE, CsvProgram(code="print('x' * 17000)"))

    async def test_container_enforces_its_own_deadline(self) -> None:
        timeout = asyncio.timeout
        async with timeout(6):
            with (
                patch("clear_sky.csv_analysis.CSV_TIMEOUT_SECONDS", 1),
                patch(
                    "clear_sky.csv_analysis.asyncio.timeout",
                    side_effect=lambda duration: timeout(duration + 10),
                ),
                self.assertRaisesRegex(CsvAnalysisError, "timed out"),
            ):
                await analyze_csv(FILE, CsvProgram(code="import time\ntime.sleep(30)"))
