from __future__ import annotations

import unittest

from sitesnap.analyzer import (
    build_forms,
    build_headings,
    build_sections,
    build_tables,
    normalize_elements,
    parse_static_html,
)


def _raw(
    element_id: str,
    tag: str,
    *,
    text: str = "",
    label: str = "",
    role: str | None = None,
    box: tuple[float, float, float, float] = (0, 0, 100, 30),
    region: str = "body",
    parent_id: str | None = None,
    order: int = 0,
    **extra: object,
) -> dict:
    data = {
        "id": element_id,
        "tag": tag,
        "text": text,
        "label": label or text,
        "role": role,
        "box": {"x": box[0], "y": box[1], "width": box[2], "height": box[3]},
        "region": region,
        "parent_id": parent_id,
        "order": order,
        "visible": True,
        "style": {},
        "classes": [],
        "flags": [],
        "aria_label": "",
    }
    data.update(extra)
    return data


class StaticHtmlTests(unittest.TestCase):
    def test_metadata_resources_and_json_ld(self) -> None:
        html = """<!doctype html>
        <html lang="ru"><head>
          <title>Тестовая страница</title>
          <meta name="description" content="Описание страницы">
          <meta property="og:title" content="OG заголовок">
          <link rel="canonical" href="/canonical">
          <link rel="stylesheet" href="/style.css">
          <script src="/app.js"></script>
          <script type="application/ld+json">{"@type": "Article", "name": "Статья"}</script>
        </head><body><h1>Заголовок</h1><a href="/x">Ссылка</a></body></html>"""
        data = parse_static_html(html, "https://example.com/base/page")
        self.assertEqual(data["title"], "Тестовая страница")
        self.assertEqual(data["description"], "Описание страницы")
        self.assertEqual(data["canonical"], "https://example.com/canonical")
        self.assertEqual(data["og"]["title"], "OG заголовок")
        self.assertEqual(data["stylesheets"], ["https://example.com/style.css"])
        self.assertEqual(data["scripts"], ["https://example.com/app.js"])
        self.assertEqual(data["structured_data"][0]["type"], "Article")
        self.assertEqual(data["structured_data"][0]["name"], "Статья")
        self.assertEqual(data["lang"], "ru")

    def test_base_tag_controls_relative_urls(self) -> None:
        html = """<html><head><base href="https://cdn.example.com/assets/"></head>
        <body><img src="logo.png"></body></html>"""
        data = parse_static_html(html, "https://example.com/")
        self.assertEqual(data["base_href"], "https://cdn.example.com/assets/")


class StructureTests(unittest.TestCase):
    def setUp(self) -> None:
        raw = [
            _raw("e1", "header", region="header", order=0),
            _raw("e2", "nav", region="nav", parent_id="e1", order=1, aria_label="Основное меню"),
            _raw("e3", "main", region="main", order=2),
            _raw("e4", "h1", text="Главный заголовок", region="main", parent_id="e3", order=3),
            _raw("e5", "form", region="form", parent_id="e3", order=4, role="search"),
            _raw("e6", "input", label="Поиск", region="form", parent_id="e5", order=5, input_type="search", form_id="e5"),
            _raw("e7", "button", label="Найти", region="form", parent_id="e5", order=6, type="submit", form_id="e5"),
            _raw("e8", "footer", region="footer", order=7),
        ]
        self.elements = normalize_elements(raw)

    def test_section_labels_are_semantic(self) -> None:
        sections = build_sections(self.elements)
        labels = {(section["kind"], section["label"]) for section in sections}
        self.assertIn(("header", "Шапка"), labels)
        self.assertIn(("nav", "Основное меню"), labels)
        self.assertIn(("main", "Главный заголовок"), labels)
        self.assertIn(("form", "Поиск"), labels)
        self.assertIn(("footer", "Подвал"), labels)

    def test_form_grouping_and_field_labels(self) -> None:
        result = build_forms(self.elements)
        self.assertEqual(len(result["forms"]), 1)
        form = result["forms"][0]
        self.assertEqual(form["label"], "Поиск")
        self.assertEqual(form["field_count"], 1)
        self.assertEqual(form["fields"][0]["label"], "Поиск")
        self.assertEqual(form["buttons"][0]["label"], "Найти")

    def test_categories_and_fixed_flag(self) -> None:
        raw = [
            _raw("e1", "button", label="Купить"),
            _raw("e2", "a", text="Ссылка", href="https://example.com"),
            _raw("e3", "img", alt="Фото", natural_width=100, natural_height=50),
            _raw("e4", "div", style={"position": "fixed"}),
        ]
        elements = normalize_elements(raw)
        self.assertEqual(elements[0]["category"], "button")
        self.assertEqual(elements[1]["category"], "link")
        self.assertEqual(elements[2]["category"], "image")
        self.assertIn("fixed", elements[3]["flags"])

    def test_role_heading_uses_aria_level(self) -> None:
        elements = normalize_elements([
            _raw("e1", "div", role="heading", text="Роль-заголовок", aria_level="3"),
        ])
        self.assertEqual(elements[0]["category"], "heading")
        headings = build_headings(elements)
        self.assertEqual(headings[0]["level"], 3)
        self.assertEqual(headings[0]["text"], "Роль-заголовок")

    def test_table_and_navbox_records(self) -> None:
        tables = build_tables([
            {
                "id": "e10",
                "index": 1,
                "kind": "data",
                "caption": "Сравнение",
                "headers": ["A", "B"],
                "rows": [["1", "2"]],
                "row_count": 2,
                "column_count": 2,
                "text": "1 | 2",
                "visible": True,
                "box": {"x": 1, "y": 2, "width": 100, "height": 50},
            },
            {
                "id": None,
                "index": 2,
                "kind": "nav",
                "headers": [],
                "rows": [],
                "row_count": 0,
                "column_count": 0,
                "text": "Python",
                "visible": False,
            },
        ])
        self.assertEqual(tables[0]["kind"], "data")
        self.assertEqual(tables[1]["kind"], "nav")
        self.assertFalse(tables[1]["is_data"])
        self.assertEqual(tables[0]["headers"], ["A", "B"])

    def test_empty_form_is_filtered(self) -> None:
        elements = normalize_elements([
            _raw("e1", "form"),
            _raw("e2", "button", label="Кнопка", parent_id="e1", form_id="e1"),
        ])
        self.assertEqual(len(build_forms(elements)["forms"]), 1)
        empty = normalize_elements([_raw("e3", "form")])
        self.assertEqual(build_forms(empty)["forms"], [])


if __name__ == "__main__":
    unittest.main()
