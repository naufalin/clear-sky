import io
import os
import unittest
from zipfile import ZipFile

from clear_sky.csv_analysis import CsvAnalysisError, CsvAttachment
from clear_sky.file_export import FileExportProgram
from clear_sky.generation import requested_file_format
from clear_sky.pptx_export import DEMO_PPTX_EXPORT, generate_pptx


class PresentationExportTests(unittest.TestCase):
    def test_selects_powerpoint_for_presentation_requests(self) -> None:
        for prompt in (
            "Generate a PowerPoint presentation with a chart",
            "Export the findings as .pptx",
            "Make an editable slide deck",
        ):
            self.assertEqual(requested_file_format(prompt), "pptx", prompt)
        self.assertIsNone(requested_file_format("What is a PowerPoint presentation?"))
        self.assertEqual(requested_file_format("Export this PowerPoint as a PDF"), "pdf")


@unittest.skipUnless(
    os.environ.get("TEST_PPTX_SANDBOX") == "1", "Requires the local PowerPoint sandbox image."
)
class PresentationSandboxTests(unittest.IsolatedAsyncioTestCase):
    async def test_renders_a_deck_with_native_chart_and_table_from_csv(self) -> None:
        source = CsvAttachment(filename="sales.csv", content="Region,Orders\nJakarta,14\nBali,5\n")
        deck = await generate_pptx(
            source, FileExportProgram(filename="sales.pptx", code=DEMO_PPTX_EXPORT)
        )
        with ZipFile(io.BytesIO(deck.data)) as presentation:
            self.assertIn(b"CSV data report", presentation.read("ppt/slides/slide1.xml"))
            chart = presentation.read("ppt/charts/chart1.xml")
            self.assertIn(b"<c:barChart>", chart)
            self.assertIn(b"Jakarta", chart)
            self.assertIn("ppt/embeddings/Microsoft_Excel_Sheet1.xlsx", presentation.namelist())
            table = presentation.read("ppt/slides/slide3.xml")
            self.assertIn(b"<a:tbl>", table)
            self.assertIn(b"Bali", table)

    async def test_rejects_a_text_box_that_extends_past_slide(self) -> None:
        program = FileExportProgram(
            filename="sales.pptx",
            code="""\
from pptx import Presentation
from pptx.util import Inches

deck = Presentation()
slide = deck.slides.add_slide(deck.slide_layouts[6])
box = slide.shapes.add_textbox(deck.slide_width - Inches(1), Inches(1), Inches(2), Inches(1))
box.text = "Quarterly sales"
deck.save("/tmp/output.pptx")
""",
        )
        with self.assertRaisesRegex(CsvAnalysisError, "within the slide"):
            await generate_pptx(None, program)

    async def test_rejects_text_that_overflows_when_rendered(self) -> None:
        program = FileExportProgram(
            filename="sales.pptx",
            code="""\
from pptx import Presentation
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.util import Inches, Pt

deck = Presentation()
slide = deck.slides.add_slide(deck.slide_layouts[6])
box = slide.shapes.add_textbox(Inches(1), deck.slide_height - Inches(0.5), Inches(2), Inches(0.4))
frame = box.text_frame
frame.word_wrap = True
frame.auto_size = MSO_AUTO_SIZE.NONE
paragraph = frame.paragraphs[0]
paragraph.text = "A long block of text " * 15
paragraph.font.size = Pt(28)
deck.save("/tmp/output.pptx")
""",
        )
        with self.assertRaisesRegex(CsvAnalysisError, "text appears clipped"):
            await generate_pptx(None, program)
