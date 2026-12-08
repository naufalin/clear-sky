import io
import re
from zipfile import ZipFile

from clear_sky.office_package import (
    REL_TYPE,
    OfficePackageError,
    checked_members,
    read_xml,
    relationship_target,
)

PROPS = r"\[Content_Types\]\.xml|_rels/\.rels|docProps/(?:app|core|custom)\.xml"
PRESENTATION_PART = re.compile(
    PROPS + r"|docProps/thumbnail\.jpeg"
    r"|ppt/(?:presentation|presProps|viewProps|tableStyles)\.xml|ppt/_rels/presentation\.xml\.rels"
    r"|ppt/(?:slides/|slideLayouts/|slideMasters/|notesSlides/|notesMasters/|charts/)(?:_rels/)?"
    r"(?:slide|slideLayout|slideMaster|notesSlide|notesMaster|chart)[0-9]+\.xml(?:\.rels)?"
    r"|ppt/theme/theme[0-9]+\.xml|ppt/media/image[0-9]+\.(?:png|jpe?g|gif|bmp|tiff?)"
    r"|ppt/printerSettings/printerSettings[0-9]+\.bin"
    r"|ppt/embeddings/Microsoft_Excel_Sheet[0-9]+\.xlsx"
)
CHART_WORKBOOK_PART = re.compile(
    PROPS + r"|xl/(?:workbook|styles|sharedStrings)\.xml|xl/_rels/workbook\.xml\.rels"
    r"|xl/worksheets/sheet[0-9]+\.xml|xl/theme/theme[0-9]+\.xml"
)
MAIN_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
EMU_PER_POINT = 12700


class SlideLayoutError(ValueError):
    pass


def check_chart_workbook(data: bytes) -> None:
    with ZipFile(io.BytesIO(data)) as archive:
        names = checked_members(archive, CHART_WORKBOOK_PART, "xlsx")
        for part in names:
            xml = read_xml(archive, part)
            if part.endswith(".rels"):
                for link in xml:
                    relationship_target(part, link, names)
            elif any(node.tag.rsplit("}", 1)[-1] in {"f", "definedName"} for node in xml.iter()):
                raise OfficePackageError("Use values for the chart data.")


def check_parts(archive: ZipFile, names: set[str]) -> None:
    workbooks: set[str] = set()
    for part in names:
        if part.endswith(".rels"):
            for link in read_xml(archive, part):
                target = relationship_target(part, link, names)
                if target.startswith("ppt/embeddings/"):
                    if (
                        not part.startswith("ppt/charts/_rels/")
                        or link.get("Type") != REL_TYPE + "package"
                    ):
                        raise OfficePackageError("Use embedded workbooks only as chart data.")
                    workbooks.add(target)
        elif part.endswith(".xml"):
            if any(
                node.tag in {P + "oleObj", P + "control"} for node in read_xml(archive, part).iter()
            ):
                raise OfficePackageError("Use native slide content and charts.")
        elif not part.endswith(".xlsx"):
            archive.read(part)  # Check the image CRC.
    if workbooks != {part for part in names if part.endswith(".xlsx")}:
        raise OfficePackageError("Use embedded workbooks only as chart data.")
    for part in workbooks:
        check_chart_workbook(archive.read(part))


def slide_text(archive: ZipFile, part: str, width: int, height: int) -> str:
    slide = read_xml(archive, part)
    shapes = slide.find(f"{P}cSld/{P}spTree")
    if slide.tag != P + "sld" or shapes is None:
        raise OfficePackageError("Use a complete slide in the presentation.")
    text = []
    for shape in shapes:
        content = " ".join(
            "".join(run.text or "" for run in para.iter(A + "t")) for para in shape.iter(A + "p")
        )
        if not content.strip():
            continue
        text.append(content)
        transform = shape.find(f"{P}spPr/{A}xfrm")
        if transform is None:
            transform = shape.find(P + "xfrm")
        if transform is not None:
            off, extent = transform.find(A + "off"), transform.find(A + "ext")
            if off is not None and extent is not None:
                x, y = int(off.attrib["x"]), int(off.attrib["y"])
                cx, cy = int(extent.attrib["cx"]), int(extent.attrib["cy"])
                if not (
                    0 <= x < x + cx <= width + EMU_PER_POINT
                    and 0 <= y < y + cy <= height + EMU_PER_POINT
                ):
                    raise SlideLayoutError("Keep text boxes and tables within the slide.")
    if not text and not any(
        shape.tag in {P + "pic", P + "graphicFrame", P + "grpSp", P + "sp"} for shape in shapes
    ):
        raise SlideLayoutError("Add content to every slide.")
    return " ".join(text)


def inspect_presentation(data: bytes) -> tuple[float, float, list[str]]:
    with ZipFile(io.BytesIO(data)) as archive:
        names = checked_members(archive, PRESENTATION_PART, "pptx")
        check_parts(archive, names)
        types = read_xml(archive, "[Content_Types].xml")
        root_links = read_xml(archive, "_rels/.rels")
        if not any(
            link.get("Type") == REL_TYPE + "officeDocument"
            and link.get("Target") == "ppt/presentation.xml"
            for link in root_links
        ) or not any(
            item.get("PartName") == "/ppt/presentation.xml" and item.get("ContentType") == MAIN_TYPE
            for item in types
        ):
            raise OfficePackageError("Use a standard .pptx presentation.")
        presentation = read_xml(archive, "ppt/presentation.xml")
        size = presentation.find(P + "sldSz")
        if presentation.tag != P + "presentation" or size is None:
            raise OfficePackageError("Use a complete PowerPoint presentation.")
        width, height = int(size.attrib["cx"]), int(size.attrib["cy"])
        if not all(
            72 * EMU_PER_POINT <= value <= 2160 * EMU_PER_POINT for value in (width, height)
        ):
            raise SlideLayoutError("Use standard slide dimensions.")
        rel_path = "ppt/_rels/presentation.xml.rels"
        slide_parts = {
            link.attrib["Id"]: relationship_target(rel_path, link, names)
            for link in read_xml(archive, rel_path)
            if link.get("Type") == REL_TYPE + "slide"
        }
        slides = [
            slide_parts[item.attrib[R + "id"]]
            for item in presentation.findall(f"{P}sldIdLst/{P}sldId")
        ]
        if not 1 <= len(slides) <= 20 or len(set(slides)) != len(slides):
            raise SlideLayoutError("Use one to twenty slides.")
        return (
            width / EMU_PER_POINT,
            height / EMU_PER_POINT,
            [slide_text(archive, part, width, height) for part in slides],
        )
