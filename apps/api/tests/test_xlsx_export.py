import io
import os
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

from clear_sky.csv_analysis import CsvAnalysisError, CsvAttachment
from clear_sky.file_export import FileExportProgram
from clear_sky.generation import DEMO_XLSX_EDIT, DEMO_XLSX_EXPORT, requested_file_format
from clear_sky.xlsx_export import (
    MAIN_TYPE,
    REL_NS,
    REL_TYPE,
    SHEET_NS,
    generate_xlsx,
    validate_workbook,
)

RELATIONSHIPS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CHART_NS = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"


def workbook_package(*, formula: str = "SUM(A1:A2)", extra: dict[str, str] | None = None) -> bytes:
    data = io.BytesIO()
    parts = {
        "[Content_Types].xml": f'<Types><Override PartName="/xl/workbook.xml" ContentType="{MAIN_TYPE}"/></Types>',
        "_rels/.rels": (
            f'<Relationships xmlns="{RELATIONSHIPS_NS}">'
            f'<Relationship Id="rId1" Type="{REL_TYPE}officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>"
        ),
        "xl/workbook.xml": (
            f'<workbook xmlns="{SHEET_NS[1:-1]}" xmlns:r="{REL_NS[1:-1]}">'
            '<sheets><sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": (
            f'<Relationships xmlns="{RELATIONSHIPS_NS}">'
            f'<Relationship Id="rId1" Type="{REL_TYPE}worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>"
        ),
        "xl/worksheets/sheet1.xml": f"<worksheet><sheetData><row><c><f>{formula}</f></c></row></sheetData></worksheet>",
    }
    if extra:
        parts.update(extra)
    with ZipFile(data, "w") as archive:
        for name, content in parts.items():
            archive.writestr(name, content)
    return data.getvalue()


class WorkbookValidationTests(unittest.TestCase):
    def test_routes_workbooks_and_preserves_csv_and_html_requests(self) -> None:
        cases = {
            "Use this sales CSV to build an Excel workbook with a summary and chart.": "xlsx",
            "Generate a sample Excel workbook": "xlsx",
            "Export as .xlsx": "xlsx",
            "Generate a CSV that can be opened in Excel": "csv",
            "Analyze this Excel workbook": None,
            "Build an interactive dashboard with Excel export": None,
        }
        for prompt, expected in cases.items():
            self.assertEqual(requested_file_format(prompt), expected, prompt)

    def test_accepts_internal_formulas_and_rejects_unexpected_package_content(self) -> None:
        validate_workbook(workbook_package())
        for data, error in (
            (b"not a workbook", "valid .xlsx"),
            (workbook_package(extra={"xl/vbaProject.bin": "unexpected"}), "macros"),
            (workbook_package(formula="WEBSERVICE(&quot;https://example.test&quot;)"), "formulas"),
            (
                workbook_package(
                    extra={
                        "xl/worksheets/_rels/sheet1.xml.rels": (
                            '<Relationships><Relationship Target="https://example.test" TargetMode="External"/></Relationships>'
                        )
                    }
                ),
                "external links",
            ),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(CsvAnalysisError, error):
                validate_workbook(data)


@unittest.skipUnless(
    os.environ.get("TEST_XLSX_SANDBOX") == "1", "Requires local Excel sandbox image."
)
class WorkbookSandboxTests(unittest.IsolatedAsyncioTestCase):
    async def test_revision_keeps_the_saved_formula_and_existing_chart(self) -> None:
        original = await generate_xlsx(
            None, FileExportProgram(filename="sample.xlsx", code=DEMO_XLSX_EXPORT)
        )
        revised = await generate_xlsx(
            None, FileExportProgram(filename="sample.xlsx", code=DEMO_XLSX_EDIT), source=original
        )
        with (
            ZipFile(io.BytesIO(original.data)) as before,
            ZipFile(io.BytesIO(revised.data)) as after,
        ):
            self.assertNotIn("xl/charts/chart2.xml", before.namelist())
            self.assertIn("xl/charts/chart1.xml", after.namelist())
            self.assertIn("xl/charts/chart2.xml", after.namelist())
            sheet = ElementTree.fromstring(after.read("xl/worksheets/sheet2.xml"))
            self.assertEqual(
                sheet.findtext(f".//{SHEET_NS}c[@r='B3']/{SHEET_NS}f"), "SUM(Data!B2:B4)"
            )
            data = ElementTree.fromstring(after.read("xl/worksheets/sheet1.xml"))
            self.assertEqual(data.findtext(f".//{SHEET_NS}c[@r='B2']/{SHEET_NS}v"), "12")
            header = data.find(f".//{SHEET_NS}c[@r='A1']")
            assert header is not None
            self.assertGreater(int(header.get("s", "0")), 0)

    async def test_docker_writes_numeric_cells_formulas_styles_and_a_live_chart(self) -> None:
        source = CsvAttachment(
            filename="sales.csv", content="Region,Amount\nEast,11\nWest,23\nEast,8\n"
        )
        file = await generate_xlsx(
            source, FileExportProgram(filename="sales.xlsx", code=DEMO_XLSX_EXPORT)
        )
        with ZipFile(io.BytesIO(file.data)) as archive:
            workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
            data = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
            summary = ElementTree.fromstring(archive.read("xl/worksheets/sheet2.xml"))
            chart = ElementTree.fromstring(archive.read("xl/charts/chart1.xml"))
            self.assertEqual(
                [sheet.get("name") for sheet in workbook.iter(SHEET_NS + "sheet")],
                ["Data", "Summary"],
            )
            self.assertEqual(
                [cell.text for cell in chart.iter(CHART_NS + "f")],
                ["Data!$A$2:$A$4", "Data!$B$2:$B$4"],
            )
            total = summary.find(f".//{SHEET_NS}c[@r='B3']")
            assert total is not None
            self.assertEqual(total.findtext(SHEET_NS + "f"), "SUM(Data!B2:B4)")
            self.assertEqual(float(total.findtext(SHEET_NS + "v") or "nan"), 42)
            self.assertEqual(data.findtext(f".//{SHEET_NS}c[@r='B2']/{SHEET_NS}v"), "11")
            header = data.find(f".//{SHEET_NS}c[@r='A1']")
            assert header is not None
            self.assertGreater(int(header.get("s", "0")), 0)
