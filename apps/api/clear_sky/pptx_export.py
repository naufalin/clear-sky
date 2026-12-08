import re

from clear_sky.csv_analysis import CsvAnalysisError, CsvAttachment, SandboxFile, run_python_program
from clear_sky.file_export import FileExport, FileExportProgram

INVALID_PRESENTATION = (
    "Write a valid .pptx with python-pptx. Use native slides, images, tables, or charts."
)
PPTX_SANDBOX_FILE = SandboxFile(
    "/tmp/output.pptx",
    "PowerPoint presentation",
    4 * 1024 * 1024,
    image="clear-sky-pptx:1",
    setup_error="The PowerPoint sandbox is unavailable. Start Docker and build clear-sky-pptx:1.",
    renderer="/opt/clear-sky/check_pptx.py",
    render_errors={
        66: INVALID_PRESENTATION,
        67: "Use one to twenty slides and keep text boxes and tables within the slide.",
        68: "Slide text appears clipped. Enlarge text boxes and table cells, shorten the text, or use another slide.",
        69: "The slide preview could not be rendered. Save the deck with standard slide sizes and visible slides.",
    },
    timeout_seconds=35,
    memory="384m",
    pids_limit=48,
    scratch_size="48m",
)
PPTX_EXPORT_REQUEST = re.compile(
    r"\b(?:as|to|into)\s+(?:(?:an?|editable|downloadable|microsoft)\s+)*"
    r"(?:powerpoint|\.?pptx|presentation|slide deck)\b(?!\s+(?:button|option|feature|link|support)\b)"
    r"|\b(?:create|generate|build|make|export|produce|download|write|draft|save|give me|need|want)\s+"
    r"(?:(?:an?|the|sample|new|short|editable|downloadable|microsoft)\s+)*"
    r"(?:powerpoint|\.?pptx|presentation|slide deck|slides)\b",
    re.IGNORECASE,
)

DEMO_PPTX_EXPORT = """\
import csv
from collections import Counter
from pathlib import Path

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt

source = Path('/tmp/input.csv')
if source.exists():
    with source.open(encoding='utf-8-sig', newline='') as input_file:
        header, *rows = csv.reader(input_file)
    title = 'CSV data report'
else:
    header = ['Region', 'Orders']
    rows = [['East', '11'], ['West', '23'], ['East', '8'], ['South', '14'], ['West', '9']]
    title = 'Sample sales report'

deck = Presentation()
deck.slide_width, deck.slide_height = Inches(40 / 3), Inches(7.5)
ink, blue, muted, pale, white = '183657', '397AC0', '43627E', 'EAF3FD', 'FFFFFF'
counts = Counter(row[0] for row in rows if row and row[0]).most_common(5)

def rgb(name):
    return RGBColor.from_string(name)

def text(slide, value, x, y, w, h, size, color=ink, bold=False):
    frame = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text_frame
    for side in ('left', 'right', 'top', 'bottom'):
        setattr(frame, 'margin_' + side, 0)
    frame.word_wrap = True
    p = frame.paragraphs[0]
    p.text = value
    p.font.name, p.font.size, p.font.bold = 'DejaVu Sans', Pt(size), bold
    p.font.color.rgb = rgb(color)

def area(slide, x, y, w, h, color):
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = rgb(color)
    shape.line.fill.background()

def slide(title_line):
    page = deck.slides.add_slide(deck.slide_layouts[6])
    text(page, title_line, 0.75, 0.62, 11.8, 0.63, 32, bold=True)
    area(page, 0.75, 1.4, 11.8, 0.035, blue)
    text(page, f'Clear Sky   /   {len(deck.slides)}', 0.75, 7.04, 11, 0.26, 10, muted)
    return page

page = slide(title)
text(page, 'Data overview', 0.75, 1.84, 11.8, 0.48, 20, bold=True)
for x, value, label in ((0.75, len(rows), 'Data rows'), (5.1, len(header), 'Columns')):
    area(page, x, 2.6, 3.95, 1.72, pale)
    text(page, f'{value:,}', x + 0.28, 2.9, 3.4, 0.56, 32, bold=True)
    text(page, label, x + 0.3, 3.57, 3.4, 0.42, 16, muted)
text(page, 'The next two slides show category counts and a sample of the source rows.', 0.75, 5.12, 11.6, 0.8, 16, muted)

page = slide('Record count by category')
if counts:
    series = CategoryChartData()
    series.categories = [label[:24] for label, _ in counts]
    series.add_series('Records', [count for _, count in counts])
    chart = page.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED, Inches(0.75), Inches(1.75),
                                  Inches(11.8), Inches(4.55), series).chart
    chart.has_legend = False
    chart.series[0].format.fill.solid()
    chart.series[0].format.fill.fore_color.rgb = rgb(blue)
else:
    text(page, 'The data has no category rows.', 0.75, 2.0, 11.4, 0.6, 18)
text(page, f'Shows up to five values in {header[0][:48]}.', 0.75, 6.47, 11.7, 0.36, 12, muted)

page = slide('Source rows')
columns = header[:4]
preview = [columns, *rows[:5]]
text(page, f'Shows {len(preview) - 1} rows and {len(columns)} columns.', 0.75, 1.72, 11.8, 0.4, 14, muted)
table = page.shapes.add_table(len(preview), len(columns), Inches(0.75), Inches(2.3),
                              Inches(11.8), Inches(0.55 * len(preview))).table
for ri, values in enumerate(preview):
    for ci in range(len(columns)):
        cell = table.cell(ri, ci)
        value = values[ci] if ci < len(values) else ''
        cell.text = value[:22] + '…' if len(value) > 22 else value
        cell.fill.solid()
        cell.fill.fore_color.rgb = rgb(ink if ri == 0 else pale if ri % 2 else white)
        font = cell.text_frame.paragraphs[0].font
        font.name, font.size, font.bold = 'DejaVu Sans', Pt(13), ri == 0
        font.color.rgb = rgb(white if ri == 0 else ink)

deck.save('/tmp/output.pptx')
"""


async def generate_pptx(
    file: CsvAttachment | None, program: FileExportProgram, *, source: FileExport | None = None
) -> FileExport:
    if source is not None:
        raise CsvAnalysisError("PowerPoint presentations support generation only.")
    if not program.filename.casefold().endswith(".pptx"):
        raise CsvAnalysisError("Use a filename ending in .pptx.")
    data = await run_python_program(file, program, export=PPTX_SANDBOX_FILE)
    return FileExport(program.filename, data)
