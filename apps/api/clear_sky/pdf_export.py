import re

from clear_sky.csv_analysis import CsvAnalysisError, CsvAttachment, SandboxFile, run_python_program
from clear_sky.file_export import FileExport, FileExportProgram

INVALID_REPORT = "Write a complete UTF-8 HTML report to /tmp/report.html for PDF rendering."
PDF_SANDBOX_FILE = SandboxFile(
    "/tmp/report.html",
    "PDF report",
    4 * 1024 * 1024,
    image="clear-sky-pdf:1",
    setup_error="The PDF sandbox is unavailable. Start Docker and build clear-sky-pdf:1.",
    python="/usr/bin/python3",
    renderer="/opt/clear-sky/render_pdf.py",
    render_errors={
        66: INVALID_REPORT,
        67: "Use 1 to 40 pages. Set a print page size such as A4 or Letter.",
        68: "Embed images and styles. Use HTTPS or internal links and omit file attachments.",
    },
    timeout_seconds=20,
    memory="192m",
)
PDF_EXPORT_REQUEST = re.compile(
    r"\b(?:as|to|into)\s+(?:(?:an?|printable|downloadable|paginated)\s+)*\.?pdf\b"
    r"(?!\s+(?:button|option|feature|link|support)\b)"
    r"|\b(?:create|generate|build|make|export|produce|download|print|write|save|give me|need|want)\s+"
    r"(?:(?:an?|the|sample|new|short|formatted|printable|paginated|downloadable)\s+)*\.?pdf\b"
    r"|\b(?:create|generate|build|make|produce|write|draft)\b[^.!?\n]{0,120}"
    r"\b(?:report|document|memo|brief|proposal)\b[^.!?\n]{0,60}\bin\s+pdf(?:\s+format)?\b",
    re.IGNORECASE,
)

DEMO_PDF_EXPORT = """\
import csv
from collections import Counter
from html import escape
from pathlib import Path
from string import Template

source = Path('/tmp/input.csv')
if source.exists():
    with source.open(encoding='utf-8-sig', newline='') as input_file:
        heading, *data = csv.reader(input_file)
    title = 'CSV data report'
else:
    heading = ['Region', 'Orders']
    data = [['East', '11'], ['West', '23'], ['East', '8'], ['South', '14'], ['West', '9']]
    title = 'Sample sales report'

counts = Counter(row[0] for row in data if row and row[0]).most_common(5)
bars = ''.join(
    f'<tr><th>{escape(label[:48])}</th><td><div class="bar" '
    f'style="width:{count * 100 / counts[0][1]:.0f}%"></div></td><td>{count:,}</td></tr>'
    for label, count in counts
)
chart = f'<table class="chart" aria-label="Record counts"><tbody>{bars}</tbody></table>' if bars else '<p>No data rows.</p>'
labels = ''.join(f'<th scope="col">{escape(label[:60])}</th>' for label in heading[:6])
rows = ''.join(
    '<tr>' + ''.join(f'<td>{escape(value[:80])}</td>' for value in row[:6]) + '</tr>'
    for row in data[:60]
)

html = Template('''<!doctype html><html lang="en"><meta charset="utf-8"><title>$title</title>
<style>
@page {
  size: A4; margin: 19mm 19mm 21mm;
  @bottom-left { content: "Clear Sky  /  Data report"; color: #415872; font: 9pt sans-serif }
  @bottom-right { content: "Page " counter(page) " of " counter(pages); color: #415872; font: 9pt sans-serif }
}
body { margin: 0; color: #172d46; font: 11pt/1.5 "DejaVu Sans", sans-serif }
h1 { color: #173c65; margin: 0 0 10pt; font-size: 27pt; line-height: 1.15 }
h2 { margin: 28pt 0 10pt; font-size: 15pt; break-after: avoid }
p { margin: 0 0 14pt; }
.lead { padding: 12pt 14pt; background: #edf4fb; }
.note { color: #415872; font-size: 9pt; margin-top: 12pt; }
table { width: 100%; border-collapse: collapse; }
td, th { text-align: left; vertical-align: top; }
.chart { table-layout: fixed }
.chart tr { break-inside: avoid }
.chart th { width: 30%; font-weight: normal; }
.chart td { padding: 6pt 9pt; }
.chart td:last-child { width: 10%; text-align: right; font-variant-numeric: tabular-nums }
.bar { background: #3777ae; height: 12pt; border-radius: 2pt; }
.appendix { break-before: page }
.data { table-layout: fixed; font-size: 10pt }
.data tr { break-inside: avoid }
.data th { background: #183d66; color: white; }
.data td, .data th { padding: 8pt 10pt; overflow-wrap: anywhere; }
.data tbody tr:nth-child(2n) { background: #edf4fb; }
thead { display: table-header-group; }
</style>
<main>
<h1>$title</h1>
<p class="lead"><strong>$row_count records</strong> across $column_count columns</p>
<h2>Record count by category</h2>
$chart
<p class="note">Categories use the first column, $category_column. The chart shows up to five categories.</p>
<section class="appendix">
<h1>Data appendix</h1>
<p>Shows $preview_count rows and up to six columns.</p>
<table class="data"><thead><tr>$columns</tr></thead><tbody>$rows</tbody></table>
</section>
</main></html>''').substitute(
    title=escape(title), row_count=f'{len(data):,}', column_count=len(heading), chart=chart,
    category_column=escape(heading[0]), preview_count=min(len(data), 60), columns=labels, rows=rows,
)
Path('/tmp/report.html').write_text(html, encoding='utf-8')
"""


async def generate_pdf(
    file: CsvAttachment | None, program: FileExportProgram, *, source: FileExport | None = None
) -> FileExport:
    if source is not None:
        raise CsvAnalysisError("PDF reports support generation only.")
    if not program.filename.casefold().endswith(".pdf"):
        raise CsvAnalysisError("Use a filename ending in .pdf.")
    data = await run_python_program(file, program, export=PDF_SANDBOX_FILE)
    if not data.startswith(b"%PDF-"):
        raise CsvAnalysisError(INVALID_REPORT)
    return FileExport(program.filename, data)
