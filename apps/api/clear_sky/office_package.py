import posixpath
import re
import zlib
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

MAX_EXPANDED_BYTES = 16 * 1024 * 1024
MAX_PARTS = 256
REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
PACKAGE_READ_ERRORS = (
    BadZipFile,
    ElementTree.ParseError,
    KeyError,
    UnicodeDecodeError,
    RuntimeError,
    NotImplementedError,
    zlib.error,
)


class OfficePackageError(ValueError):
    pass


def checked_members(archive: ZipFile, allowed: re.Pattern[str], extension: str) -> set[str]:
    parts = archive.infolist()
    names = set(archive.namelist())
    if len(parts) > MAX_PARTS or sum(part.file_size for part in parts) > MAX_EXPANDED_BYTES:
        raise OfficePackageError(
            f"The .{extension} file contains too much data. Use fewer images or rows."
        )
    if len(parts) != len(names) or any(not allowed.fullmatch(part) for part in names):
        raise OfficePackageError(f"Use a standard .{extension} without macros or embedded files.")
    return names


def read_xml(archive: ZipFile, part: str) -> ElementTree.Element:
    content = archive.read(part).decode("utf-8-sig")
    if "<!DOCTYPE" in content or "<!ENTITY" in content:
        raise OfficePackageError("Remove custom XML declarations from the file.")
    return ElementTree.fromstring(content)


def relationship_target(part: str, link: ElementTree.Element, names: set[str]) -> str:
    target = link.get("Target", "")
    if link.get("TargetMode", "Internal") != "Internal" or not re.fullmatch(r"/?[\w./-]+", target):
        raise OfficePackageError("Remove external links from the file.")
    directory = part.partition("/_rels/")[0] if part != "_rels/.rels" else ""
    path = posixpath.normpath(posixpath.join(directory, target)).lstrip("/")
    if path not in names:
        raise OfficePackageError(
            "The file refers to a missing part. Save it as a complete document."
        )
    return path
