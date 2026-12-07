import io
import posixpath
import re
import zlib
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from clear_sky.csv_analysis import CsvAnalysisError, CsvAttachment, SandboxFile, run_python_program
from clear_sky.file_export import FileExport, FileExportProgram

XLSX_SANDBOX_FILE = SandboxFile(
    "/tmp/output.xlsx",
    "Excel workbook",
    2 * 1024 * 1024,
    image="clear-sky-xlsx:2",
    setup_error="The Excel sandbox is unavailable. Start Docker and build clear-sky-xlsx:2.",
)
XLSX_EXPORT_REQUEST = re.compile(
    r"\b(?:as|to|into)\s+(?:(?:an?|editable|downloadable|microsoft)\s+)*"
    r"(?:excel(?:\s+(?:workbook|spreadsheet|file))?|workbook|\.?xlsx)\b"
    r"|\b(?:create|generate|build|make|export|produce|download|write|save|give me|need|want)\s+"
    r"(?:(?:an?|the|sample|new|small|synthetic|formatted|editable|downloadable|microsoft|sales|multi[- ]sheet)\s+)*"
    r"(?:excel(?:\s+(?:workbook|spreadsheet|file))?|workbook|\.?xlsx)\b"
    r"(?!\s+(?:button|option|feature|link|support|functions|tips)\b)",
    re.IGNORECASE,
)
PACKAGE_LIMIT = 16 * 1024 * 1024
PACKAGE_PART = re.compile(
    r"\[Content_Types\]\.xml|_rels/\.rels|docProps/(?:app|core|custom)\.xml"
    r"|xl/(?:workbook|styles|sharedStrings|metadata|calcChain)\.xml|xl/_rels/workbook\.xml\.rels"
    r"|xl/(?:worksheets/|chartsheets/)(?:_rels/)?sheet[0-9]+\.xml(?:\.rels)?"
    r"|xl/(?:charts/|drawings/)(?:_rels/)?(?:chart|drawing)[0-9]+\.xml(?:\.rels)?"
    r"|xl/(?:theme/theme|tables/table)[0-9]+\.xml"
    r"|xl/media/image[0-9]+\.(?:png|jpe?g|gif|bmp)"
)
MAIN_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
SHEET_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
FORMULA_PARTS = {
    "f",
    "formula",
    "formula1",
    "formula2",
    "definedName",
    "calculatedColumnFormula",
    "totalsRowFormula",
}
FORMULA_TEXT = re.compile(r'"(?:[^"]|"")*"')
EXTERNAL_FORMULA = re.compile(
    r"\||\[(?:[0-9]+|[^\]]*\.xls[^\]]*)\]"
    r"|\b(?:WEBSERVICE|HYPERLINK|RTD|CALL|REGISTER\.ID|INDIRECT|IMAGE|STOCKHISTORY|PY)\s*\(",
    re.IGNORECASE,
)
INVALID_WORKBOOK = "Write a valid .xlsx with XlsxWriter and close the workbook."


def read_workbook_xml(archive: ZipFile, part: str) -> ElementTree.Element:
    content = archive.read(part).decode("utf-8-sig")
    if "<!DOCTYPE" in content or "<!ENTITY" in content:
        raise CsvAnalysisError("Remove custom XML declarations from the workbook.")
    return ElementTree.fromstring(content)


def relationship_target(part: str, link: ElementTree.Element, names: set[str]) -> str:
    target = link.get("Target", "")
    if link.get("TargetMode", "Internal") != "Internal" or not re.fullmatch(r"/?[\w./-]+", target):
        raise CsvAnalysisError("Remove external links from the workbook.")
    directory = part.partition("/_rels/")[0] if part != "_rels/.rels" else ""
    path = posixpath.normpath(posixpath.join(directory, target)).lstrip("/")
    if path not in names:
        raise CsvAnalysisError("The workbook refers to a missing part. Close it before saving.")
    return path


def validate_workbook(data: bytes) -> None:
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            parts = archive.infolist()
            names = set(archive.namelist())
            if len(parts) > 256 or sum(part.file_size for part in parts) > PACKAGE_LIMIT:
                raise CsvAnalysisError(
                    "The workbook contains too much data. Use fewer rows or images."
                )
            if len(parts) != len(names) or any(not PACKAGE_PART.fullmatch(part) for part in names):
                raise CsvAnalysisError("Use a standard .xlsx without macros or embedded files.")

            root_links = read_workbook_xml(archive, "_rels/.rels")
            if not any(
                link.get("Type") == REL_TYPE + "officeDocument"
                and relationship_target("_rels/.rels", link, names) == "xl/workbook.xml"
                for link in root_links
            ):
                raise CsvAnalysisError(INVALID_WORKBOOK)

            content_types = read_workbook_xml(archive, "[Content_Types].xml")
            if not any(
                item.get("PartName") == "/xl/workbook.xml" and item.get("ContentType") == MAIN_TYPE
                for item in content_types
            ):
                raise CsvAnalysisError(INVALID_WORKBOOK)

            workbook = read_workbook_xml(archive, "xl/workbook.xml")
            links = read_workbook_xml(archive, "xl/_rels/workbook.xml.rels")
            sheet_targets = {
                link.get("Id")
                for link in links
                if link.get("Type") == REL_TYPE + "worksheet"
                and relationship_target("xl/_rels/workbook.xml.rels", link, names).startswith(
                    "xl/worksheets/"
                )
            }
            if not any(
                sheet.get(REL_NS + "id") in sheet_targets
                for sheet in workbook.findall(f"{SHEET_NS}sheets/{SHEET_NS}sheet")
            ):
                raise CsvAnalysisError("Add at least one worksheet to the workbook.")

            for part in names:
                if not part.endswith((".xml", ".rels")):
                    archive.read(part)  # Check the image CRC before saving the package.
                    continue
                xml = read_workbook_xml(archive, part)
                if part.endswith(".rels"):
                    for link in xml:
                        relationship_target(part, link, names)
                    continue
                for element in xml.iter():
                    tag = element.tag.rsplit("}", 1)[-1]
                    if (
                        tag in FORMULA_PARTS
                        and element.text
                        and EXTERNAL_FORMULA.search(FORMULA_TEXT.sub("", element.text))
                    ):
                        raise CsvAnalysisError(
                            "Use formulas that refer only to data in this workbook."
                        )
    except (
        BadZipFile,
        ElementTree.ParseError,
        KeyError,
        UnicodeDecodeError,
        RuntimeError,
        NotImplementedError,
        zlib.error,
    ):
        raise CsvAnalysisError(INVALID_WORKBOOK) from None


def worksheet_names(data: bytes) -> list[str]:
    with ZipFile(io.BytesIO(data)) as archive:
        workbook = read_workbook_xml(archive, "xl/workbook.xml")
    return [
        sheet.attrib["name"]
        for sheet in workbook.iter(SHEET_NS + "sheet")
        if "name" in sheet.attrib
    ]


async def generate_xlsx(
    file: CsvAttachment | None, program: FileExportProgram, *, source: FileExport | None = None
) -> FileExport:
    if not program.filename.casefold().endswith(".xlsx"):
        raise CsvAnalysisError("Use a filename ending in .xlsx.")
    data = await run_python_program(
        file,
        program,
        export=XLSX_SANDBOX_FILE,
        source=(source.source_path, source.data) if source else None,
    )
    validate_workbook(data)
    return FileExport(program.filename, data)
