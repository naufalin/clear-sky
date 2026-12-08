import io
import re
from zipfile import ZipFile

from clear_sky.csv_analysis import CsvAnalysisError, CsvAttachment, SandboxFile, run_python_program
from clear_sky.file_export import FileExport, FileExportProgram
from clear_sky.office_package import (
    PACKAGE_READ_ERRORS,
    REL_TYPE,
    OfficePackageError,
    checked_members,
    read_xml,
    relationship_target,
)

DOCX_SANDBOX_FILE = SandboxFile(
    "/tmp/output.docx",
    "Word document",
    4 * 1024 * 1024,
    image="clear-sky-docx:1",
    setup_error="The Word sandbox is unavailable. Start Docker and build clear-sky-docx:1.",
)
DOCX_EXPORT_REQUEST = re.compile(
    r"\b(?:as|to|into)\s+(?:(?:an?|editable|downloadable|microsoft)\s+)*(?:word|\.?docx)\b"
    r"(?!\s+(?:button|count|option|feature|link|support)\b)"
    r"|\b(?:create|generate|build|make|export|produce|download|write|save|give me|need|want)\s+"
    r"(?:(?:an?|the|sample|new|short|formatted|editable|downloadable|microsoft)\s+)*"
    r"(?:word\s+(?:document|report|file|memo|brief)|\.?docx)\b"
    r"|\b(?:create|generate|build|make|produce|write|draft)\b[^.!?\n]{0,120}"
    r"\b(?:report|document|memo|brief|proposal)\b[^.!?\n]{0,60}\bin\s+(?:microsoft\s+)?word\b",
    re.IGNORECASE,
)
PACKAGE_PART = re.compile(
    r"\[Content_Types\]\.xml|_rels/\.rels|docProps/(?:app|core|custom)\.xml|docProps/thumbnail\.jpeg"
    r"|customXml/(?:item[0-9]+|itemProps[0-9]+)\.xml|customXml/_rels/item[0-9]+\.xml\.rels"
    r"|word/(?:document|styles|stylesWithEffects|settings|webSettings|fontTable|numbering|footnotes|endnotes|comments)\.xml"
    r"|word/(?:header|footer)[0-9]+\.xml|word/theme/theme[0-9]+\.xml"
    r"|word/_rels/(?:document|(?:header|footer)[0-9]+|footnotes|endnotes|comments)\.xml\.rels"
    r"|word/media/image[0-9]+\.(?:png|jpe?g|gif|bmp|tiff?)"
)
MAIN_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ACTIVE_TAGS = {
    WORD_NS + name for name in ("altChunk", "control", "object", "mailMerge", "dataSource")
}
LOCAL_FIELDS = {"PAGE", "NUMPAGES", "SECTION", "SECTIONPAGES", "SEQ", "REF", "PAGEREF", "TOC"}
INVALID_DOCUMENT = "Write a valid .docx with python-docx and save it to /tmp/output.docx."

DEMO_DOCX_EXPORT = """\
import csv
from collections import Counter
from io import BytesIO
from pathlib import Path

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from PIL import Image, ImageDraw, ImageFont

source = Path('/tmp/input.csv')
if source.exists():
    with source.open(encoding='utf-8-sig', newline='') as input_file:
        header, *rows = csv.reader(input_file)
else:
    header = ['Region', 'Orders']
    rows = [['East', '11'], ['West', '23'], ['East', '8']]

doc = Document()
doc.core_properties.title = 'CSV summary' if source.exists() else 'Sample sales report'
for name in ('Title', 'Heading 1'):
    doc.styles[name].font.color.rgb = RGBColor.from_string('214E7A')
doc.styles['Normal'].font.size = Pt(11)
doc.add_heading(doc.core_properties.title, 0)
doc.add_paragraph(f'The data contains {len(rows):,} rows and {len(header):,} columns.')
doc.add_heading('Data preview', 1)
columns = header[:6]
table = doc.add_table(rows=1, cols=len(columns))
table.style = 'Light Shading Accent 1'
for cell, label in zip(table.rows[0].cells, columns):
    cell.text = label[:120]
for row in rows[:6]:
    for cell, value in zip(table.add_row().cells, row):
        cell.text = value[:120]

counts = Counter(row[0] for row in rows if row and row[0]).most_common(3)
if counts:
    doc.add_heading('Record count by category', 1)
    chart = Image.new('RGB', (820, 46 + 54 * len(counts)), '#EFF5FC')
    draw = ImageDraw.Draw(chart)
    font = ImageFont.load_default(size=23)
    for index, (name, count) in enumerate(counts):
        y = 23 + 54 * index
        draw.text((22, y), name[:14], font=font, fill='#183655')
        width = 450 * count // counts[0][1]
        draw.rounded_rectangle((253, y, 253 + max(width, 5), y + 28), radius=5, fill='#3777AE')
        draw.text((267 + width, y), f'{count:,}', font=font, fill='#183655')
    buf = BytesIO()
    chart.save(buf, format='PNG')
    buf.seek(0)
    picture = doc.add_picture(buf, width=Inches(6))
    picture._inline.docPr.set('descr', 'Record count for the three most frequent categories')
    doc.add_paragraph(f'Categories come from the first column, {header[0]}.')

doc.save('/tmp/output.docx')
"""


def validate_document(data: bytes) -> None:
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            names = checked_members(archive, PACKAGE_PART, "docx")
            root_links = read_xml(archive, "_rels/.rels")
            types = read_xml(archive, "[Content_Types].xml")
            if not any(
                link.get("Type") == REL_TYPE + "officeDocument"
                and relationship_target("_rels/.rels", link, names) == "word/document.xml"
                for link in root_links
            ) or not any(
                item.get("PartName") == "/word/document.xml"
                and item.get("ContentType") == MAIN_TYPE
                for item in types
            ):
                raise CsvAnalysisError(INVALID_DOCUMENT)
            document = read_xml(archive, "word/document.xml")
            body = document.find(WORD_NS + "body")
            if document.tag != WORD_NS + "document" or body is None:
                raise CsvAnalysisError(INVALID_DOCUMENT)
            if not (
                any((text.text or "").strip() for text in body.iter(WORD_NS + "t"))
                or any(body.iter(WORD_NS + "drawing"))
            ):
                raise CsvAnalysisError("Add text or an image to the Word document.")

            for part in sorted(names):
                if not part.endswith((".xml", ".rels")):
                    archive.read(part)  # Check the image CRC before saving the document.
                    continue
                xml = document if part == "word/document.xml" else read_xml(archive, part)
                if part.endswith(".rels"):
                    for link in xml:
                        relationship_target(part, link, names)
                    continue
                for element in xml.iter():
                    if element.tag in ACTIVE_TAGS:
                        raise CsvAnalysisError(
                            "Use text, tables, and embedded images in the Word document."
                        )
                    if element.tag in (WORD_NS + "instrText", WORD_NS + "fldSimple"):
                        instruction = element.get(WORD_NS + "instr", element.text or "").split()
                        if instruction and instruction[0].upper() not in LOCAL_FIELDS:
                            raise CsvAnalysisError(
                                "Use plain text and local fields such as page numbers."
                            )
    except OfficePackageError as error:
        raise CsvAnalysisError(str(error)) from None
    except PACKAGE_READ_ERRORS:
        raise CsvAnalysisError(INVALID_DOCUMENT) from None


async def generate_docx(
    file: CsvAttachment | None, program: FileExportProgram, *, source: FileExport | None = None
) -> FileExport:
    if source is not None:
        raise CsvAnalysisError("Word documents support generation only.")
    if not program.filename.casefold().endswith(".docx"):
        raise CsvAnalysisError("Use a filename ending in .docx.")
    data = await run_python_program(file, program, export=DOCX_SANDBOX_FILE)
    validate_document(data)
    return FileExport(program.filename, data)
