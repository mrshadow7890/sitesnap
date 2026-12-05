from __future__ import annotations

import argparse
import unittest

from sitesnap.capture import SnapshotError
from sitesnap.cli import _normalize_url, _parse_viewport


class CliTests(unittest.TestCase):
    def test_url_without_scheme_gets_https(self) -> None:
        self.assertEqual(_normalize_url("example.com/path"), "https://example.com/path")

    def test_url_with_http_is_preserved(self) -> None:
        self.assertEqual(_normalize_url("http://example.com"), "http://example.com")

    def test_non_http_scheme_rejected(self) -> None:
        with self.assertRaises(SnapshotError):
            _normalize_url("ftp://example.com")

    def test_url_without_host_rejected(self) -> None:
        with self.assertRaises(SnapshotError):
            _normalize_url("https:///path")

    def test_viewport_parsing(self) -> None:
        self.assertEqual(_parse_viewport("1440x900"), (1440, 900))
        self.assertEqual(_parse_viewport("1920×1080"), (1920, 1080))

    def test_invalid_viewport_rejected(self) -> None:
        with self.assertRaises(argparse.ArgumentTypeError):
            _parse_viewport("100x100")
        with self.assertRaises(argparse.ArgumentTypeError):
            _parse_viewport("wide")


if __name__ == "__main__":
    unittest.main()
