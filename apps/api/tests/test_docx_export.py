import io
import os
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

from clear_sky.csv_analysis import CsvAnalysisError, CsvAttachment
from clear_sky.docx_export import (
    DEMO_DOCX_EXPORT,
    MAIN_TYPE,
    WORD_NS,
    generate_docx,
    validate_document,
)
from clear_sky.file_export import FileExportProgram
from clear_sky.generation import requested_file_format
from clear_sky.office_package import REL_TYPE


def word_package(*, extra: dict[str, str] | None = None) -> bytes:
    parts = {
        "[Content_Types].xml": f'<Types><Override PartName="/word/document.xml" ContentType="{MAIN_TYPE}"/></Types>',
        "_rels/.rels": f'<Relationships><Relationship Type="{REL_TYPE}officeDocument" Target="word/document.xml"/></Relationships>',
        "word/document.xml": f'<w:document xmlns:w="{WORD_NS[1:-1]}"><w:body><w:p><w:r><w:t>Report</w:t></w:r></w:p></w:body></w:document>',
    }
    parts.update(extra or {})
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        for name, content in parts.items():
            archive.writestr(name, content)
    return output.getvalue()


class WordValidationTests(unittest.TestCase):
    def test_selects_word_for_requests_to_create_or_export_a_document(self) -> None:
        for prompt in (
            "Generate a sample Word report with a chart",
            "Export the findings as .docx",
            "Write a project status report in Word",
            "Create a Word document with an interactive chart",
        ):
            self.assertEqual(requested_file_format(prompt), "docx", prompt)
        self.assertIsNone(
            requested_file_format("Build an interactive dashboard with an export to Word button")
        )
        self.assertEqual(requested_file_format("Build an Excel workbook"), "xlsx")

    def test_checks_the_word_package_and_rejects_embedded_files_and_external_links(self) -> None:
        validate_document(word_package())
        for data, message in (
            (b"incomplete report", "valid .docx"),
            (word_package(extra={"word/vbaProject.bin": "unexpected"}), "macros or embedded files"),
            (
                word_package(
                    extra={
                        "word/_rels/document.xml.rels": (
                            '<Relationships><Relationship Target="https://example.test/info" TargetMode="External"/></Relationships>'
                        )
                    }
                ),
                "external links",
            ),
        ):
            with self.subTest(error=message), self.assertRaisesRegex(CsvAnalysisError, message):
                validate_document(data)


@unittest.skipUnless(
    os.environ.get("TEST_DOCX_SANDBOX") == "1", "Requires the local Word sandbox image."
)
class WordSandboxTests(unittest.IsolatedAsyncioTestCase):
    async def test_generates_an_editable_report_with_an_embedded_image(self) -> None:
        source = CsvAttachment(
            filename="sales.csv", content="Region,Orders\nEast,11\nWest,23\nSouth,8\n"
        )
        program = FileExportProgram(filename="report.docx", code=DEMO_DOCX_EXPORT)
        file = await generate_docx(source, program)
        with ZipFile(io.BytesIO(file.data)) as archive:
            document = ElementTree.fromstring(archive.read("word/document.xml"))
            table = document.find(f".//{WORD_NS}tbl")
            assert table is not None
            self.assertEqual(
                [node.text for node in table.iter(WORD_NS + "t")],
                ["Region", "Orders", "East", "11", "West", "23", "South", "8"],
            )
            styles = {node.get(WORD_NS + "val") for node in document.iter(WORD_NS + "pStyle")}
            self.assertTrue({"Title", "Heading1"}.issubset(styles))
            self.assertIsNotNone(document.find(f".//{WORD_NS}drawing"))
            self.assertTrue(archive.read("word/media/image1.png").startswith(b"\x89PNG\r\n\x1a\n"))
