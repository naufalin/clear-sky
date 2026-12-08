import os
import subprocess
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unicodedata import normalize
from xml.etree import ElementTree

from clear_sky.office_package import PACKAGE_READ_ERRORS
from clear_sky.presentation_package import SlideLayoutError, inspect_presentation

XHTML = "{http://www.w3.org/1999/xhtml}"
PAGE_TOLERANCE = 1.0
MACRO_SETTINGS = """\
<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry">
 <item oor:path="/org.openoffice.Office.Common/Security/Scripting">
  <prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop>
 </item>
</oor:items>
"""


def text_counts(text: str) -> Counter[str]:
    # Word wrapping and ligatures can change extraction without losing text.
    return Counter(c for c in normalize("NFKC", text).casefold() if c.isalnum())


def rendered_pages(data: bytes) -> list[ElementTree.Element]:
    with TemporaryDirectory() as temporary:
        folder = Path(temporary)
        profile = folder / "profile"
        (profile / "user").mkdir(parents=True)
        (profile / "user" / "registrymodifications.xcu").write_text(
            MACRO_SETTINGS, encoding="utf-8"
        )
        input_file = folder / "slides.pptx"
        input_file.write_bytes(data)
        subprocess.run(
            [
                "soffice",
                f"-env:UserInstallation={profile.as_uri()}",
                "--headless",
                "--norestore",
                "--convert-to",
                "pdf:impress_pdf_Export",
                "--outdir",
                temporary,
                str(input_file),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env={
                **os.environ,
                "HOME": temporary,
                "TMPDIR": temporary,
                "XDG_RUNTIME_DIR": temporary,
                "SAL_USE_VCLPLUGIN": "svp",
            },
        )
        layout = subprocess.run(
            ["pdftotext", "-enc", "UTF-8", "-bbox", str(folder / "slides.pdf"), "-"],
            check=True,
            capture_output=True,
        ).stdout
    return list(ElementTree.fromstring(layout).iter(XHTML + "page"))


def main() -> int:
    data = sys.stdin.buffer.read()
    try:
        width, height, slides = inspect_presentation(data)
    except SlideLayoutError:
        return 67
    except (ValueError, *PACKAGE_READ_ERRORS):
        return 66
    try:
        pages = rendered_pages(data)
        if len(pages) != len(slides):
            return 69
        for page, text in zip(pages, slides, strict=True):
            if (
                abs(float(page.attrib["width"]) - width) > PAGE_TOLERANCE
                or abs(float(page.attrib["height"]) - height) > PAGE_TOLERANCE
            ):
                return 69
            words = list(page.iter(XHTML + "word"))
            visible = text_counts(" ".join(word.text or "" for word in words))
            if text_counts(text) - visible:
                return 68
            if any(
                float(word.attrib["xMin"]) < -PAGE_TOLERANCE
                or float(word.attrib["yMin"]) < -PAGE_TOLERANCE
                or float(word.attrib["xMax"]) > width + PAGE_TOLERANCE
                or float(word.attrib["yMax"]) > height + PAGE_TOLERANCE
                for word in words
            ):
                return 68
    except (OSError, subprocess.CalledProcessError, ElementTree.ParseError, KeyError, ValueError):
        return 69
    sys.stdout.buffer.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
