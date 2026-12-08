import json
import os
import unittest

from clear_sky.csv_analysis import (
    CsvAnalysisError,
    CsvAttachment,
    docker_command,
    local_docker_socket,
)
from clear_sky.file_export import FileExportProgram
from clear_sky.generation import requested_file_format
from clear_sky.pdf_export import DEMO_PDF_EXPORT, PDF_SANDBOX_FILE, generate_pdf


class PdfExportTests(unittest.TestCase):
    def test_selects_printable_pdf_for_report_requests(self) -> None:
        for prompt in (
            "Generate a paginated PDF report with page numbers",
            "Export the findings as .pdf",
            "Write a sales report in PDF format",
            "Create a printable PDF with an HTML chart",
        ):
            self.assertEqual(requested_file_format(prompt), "pdf", prompt)
        self.assertIsNone(
            requested_file_format("Build an interactive dashboard with an export to PDF button")
        )
        self.assertEqual(requested_file_format("Build a Word report"), "docx")


@unittest.skipUnless(
    os.environ.get("TEST_PDF_SANDBOX") == "1", "Requires the local PDF sandbox image."
)
class PdfSandboxTests(unittest.IsolatedAsyncioTestCase):
    async def test_paginates_attached_data_and_keeps_table_headers_and_page_numbers(self) -> None:
        source = CsvAttachment(
            filename="sales.csv",
            content="Region,Orders\n" + "".join(f"Region {n},{n}\n" for n in range(1, 56)),
        )
        report = await generate_pdf(
            source, FileExportProgram(filename="sales.pdf", code=DEMO_PDF_EXPORT)
        )
        self.assertTrue(report.data.startswith(b"%PDF-"))

        env = {
            key: os.environ[key] for key in ("PATH", "HOME", "DOCKER_CONFIG") if key in os.environ
        }
        host = await local_docker_socket(env)
        status, output = await docker_command(
            "--host",
            host,
            "run",
            "--rm",
            "-i",
            "--pull",
            "never",
            "--network",
            "none",
            "--read-only",
            "--user",
            "65534:65534",
            PDF_SANDBOX_FILE.image,
            "/usr/bin/python3",
            "-I",
            "-c",
            "import io, json, sys; from pypdf import PdfReader; "
            "print(json.dumps([page.extract_text() for page in PdfReader(io.BytesIO(sys.stdin.buffer.read())).pages]))",
            env=env,
            payload=report.data,
        )
        self.assertEqual(status, 0)
        pages: list[str] = json.loads(output)
        self.assertGreaterEqual(len(pages), 3)
        self.assertIn("55 records", pages[0])
        self.assertIn("Data appendix", pages[1])
        self.assertIn("Region 55", pages[-1])
        for number, page in enumerate(pages, 1):
            self.assertIn(f"Page {number} of {len(pages)}", page)
            if number > 1:
                self.assertIn("Region Orders", page)

    async def test_rejects_missing_layout_content_and_external_assets(self) -> None:
        for html, message in (
            ("<html><body></body></html>", "complete UTF-8 HTML report"),
            ("<style>@page { size: 10px 10px; margin: 0 }</style><p>Report</p>", "print page size"),
            (
                '<h1>Report</h1><img src="https://example.test/chart.png">',
                "Embed images and styles",
            ),
        ):
            code = f"from pathlib import Path\nPath('/tmp/report.html').write_text({html!r}, encoding='utf-8')"
            program = FileExportProgram(filename="report.pdf", code=code)
            with self.subTest(error=message), self.assertRaisesRegex(CsvAnalysisError, message):
                await generate_pdf(None, program)
