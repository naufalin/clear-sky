import io
import sys
from urllib.parse import urlsplit

# The Docker image supplies the renderer and PDF reader.
from pypdf import PdfReader  # ty: ignore[import-not-found]
from weasyprint import HTML  # ty: ignore[import-not-found]
from weasyprint.urls import URLFetcher  # ty: ignore[import-not-found]

MAX_PAGES = 40


def main() -> int:
    blocked_asset = False
    fetcher = URLFetcher(allowed_protocols={"data"})

    def embedded_asset(url: str):
        nonlocal blocked_asset
        if urlsplit(url).scheme != "data":
            blocked_asset = True
            raise ValueError("Embed the asset as a data URL.")
        return fetcher.fetch(url)

    try:
        html = sys.stdin.buffer.read().decode("utf-8-sig")
        if not html.strip():
            return 66
        source = HTML(string=html, url_fetcher=embedded_asset)
        body = source.etree_element.find("body")
        if body is None or not (
            any(text.strip() for text in body.itertext())
            or any(node.tag.rsplit("}", 1)[-1] in ("img", "svg") for node in body.iter())
        ):
            return 66
        document = source.render()
        if blocked_asset or document.metadata.attachments:
            return 68
        if not 1 <= len(document.pages) <= MAX_PAGES:
            return 67
        for page in document.pages:
            if not (96 <= page.width <= 1920 and 96 <= page.height <= 1920):
                return 67
            for kind, target, _, _ in page.links:
                if kind != "internal" and (
                    kind != "external" or urlsplit(target).scheme != "https"
                ):
                    return 68

        data = document.write_pdf()
        if blocked_asset:
            return 68
        pdf = PdfReader(io.BytesIO(data), strict=True)
        if len(pdf.pages) != len(document.pages):
            return 66
        for page, layout in zip(pdf.pages, document.pages, strict=True):
            if not page.get("/Contents") or (
                abs(float(page.mediabox.width) - layout.width * 0.75) > 0.5
                or abs(float(page.mediabox.height) - layout.height * 0.75) > 0.5
            ):
                return 66
    except Exception:  # noqa: BLE001 - Keep renderer diagnostics inside the sandbox.
        return 66
    sys.stdout.buffer.write(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
