from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sitesnap.utils import (
    atomic_write_json,
    atomic_write_text,
    box_area,
    clean_text,
    clip,
    format_box,
    safe_name,
    unique_output_dir,
)


class UtilsTests(unittest.TestCase):
    def test_clean_text_collapses_whitespace_and_invisible_chars(self) -> None:
        value = "  Привет\u200b\n\nмир\t!  "
        self.assertEqual(clean_text(value), "Привет мир !")
        self.assertEqual(clean_text("Заголовок\u00a0страницы"), "Заголовок страницы")

    def test_clip_adds_ellipsis(self) -> None:
        self.assertEqual(clip("abcdef", 4), "abc…")
        self.assertEqual(clip("abc", 10), "abc")

    def test_safe_name_handles_windows_reserved_name(self) -> None:
        self.assertEqual(safe_name("CON"), "_CON")
        self.assertEqual(safe_name("my page/name"), "my_page_name")
        self.assertEqual(safe_name(""), "page")

    def test_box_helpers(self) -> None:
        box = {"x": 1.26, "y": 2, "width": 10, "height": 4}
        self.assertEqual(box_area(box), 40)
        self.assertEqual(format_box(box), "(1.3, 2, 10, 4)")
        self.assertEqual(format_box(None), "(0, 0, 0, 0)")

    def test_unique_output_dir_does_not_reuse_folder(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = unique_output_dir(root, "page")
            first.mkdir()
            second = unique_output_dir(root, "page")
            self.assertNotEqual(first, second)
            self.assertEqual(second.name, "page_2")

    def test_atomic_writes_utf8(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            text_path = root / "a.txt"
            json_path = root / "a.json"
            atomic_write_text(text_path, "Привет")
            atomic_write_json(json_path, {"ключ": "значение"})
            self.assertEqual(text_path.read_text(encoding="utf-8"), "Привет")
            self.assertIn("значение", json_path.read_text(encoding="utf-8"))
            self.assertFalse((root / "a.txt.tmp").exists())


if __name__ == "__main__":
    unittest.main()
