import unittest

from clear_sky.csv_analysis import CsvAnalysisError
from clear_sky.csv_export import validate_export
from clear_sky.generation import requested_file_format


class CsvExportContractTests(unittest.TestCase):
    def test_recognizes_exports_and_keeps_existing_artifact_requests(self) -> None:
        for prompt in ("Generate a sample CSV", "Save the totals as CSV", "Turn this into a CSV"):
            self.assertEqual(requested_file_format(prompt), "csv", prompt)
        for prompt in (
            "Analyze this CSV",
            "Create an interactive dashboard with an export to CSV button",
            "Add an export to CSV option to the chart",
        ):
            self.assertIsNone(requested_file_format(prompt), prompt)

    def test_validates_utf8_headers_columns_and_literal_cells(self) -> None:
        validate_export('\ufeffname,total\r\n"Café, West",-12\r\n'.encode())
        for data, error in (
            (b"", "header"),
            (b"name,total\nWest\n", "same number of columns"),
            (b"name,total\n\xff,12\n", "UTF-8"),
            (b"name,total\nWest,=2+2\n", "apostrophe"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(CsvAnalysisError, error):
                validate_export(data)
