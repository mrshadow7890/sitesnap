from __future__ import annotations

import copy
import json
import unittest

from sitesnap.reports import render_structure_txt
from sitesnap.semantic import _guess_page_type, build_semantic


def _box(x: float, y: float, width: float, height: float) -> dict[str, float]:
    return {"x": x, "y": y, "width": width, "height": height}


def _element(
    element_id: str,
    tag: str,
    category: str,
    *,
    label: str = "",
    text: str = "",
    box: tuple[float, float, float, float] = (0, 0, 100, 30),
    region: str = "main",
    parent_id: str | None = None,
    order: int = 0,
    href: str | None = None,
    alt: str | None = None,
    input_type: str | None = None,
    importance: int = 40,
    style: dict | None = None,
    classes: list[str] | None = None,
    flags: list[str] | None = None,
    form_id: str | None = None,
    options: list | None = None,
) -> dict:
    return {
        "id": element_id,
        "tag": tag,
        "category": category,
        "label": label or text,
        "text": text,
        "box": _box(*box),
        "region": region,
        "parent_id": parent_id,
        "order": order,
        "href": href,
        "alt": alt,
        "input_type": input_type,
        "importance": importance,
        "style": style or {},
        "classes": classes or [],
        "flags": flags or [],
        "form_id": form_id,
        "options": options or [],
        "visible": True,
        "interactive": category in {"button", "field", "link"},
        "required": False,
        "name": None,
        "placeholder": None,
        "dom_id": None,
        "selector": tag,
        "aria_label": "",
        "aria_hidden": None,
        "current_src": None,
        "src": None,
        "type": None,
        "checked": None,
    }


class SemanticTests(unittest.TestCase):
    def setUp(self) -> None:
        long_text = (
            "Это основной абзац страницы, который описывает продукт и его преимущества. "
            "Он достаточно длинный, чтобы считаться содержательным текстом, а не подписью."
        )
        elements = [
            _element("e1", "header", "landmark", label="Шапка", region="header", order=0),
            _element("e2", "nav", "landmark", label="Меню", region="nav", parent_id="e1", order=1),
            _element("e3", "a", "link", label="Главная", href="https://example.com/", region="nav", parent_id="e2", order=2),
            _element("e4", "a", "link", label="Каталог", href="https://example.com/catalog", region="nav", parent_id="e2", order=3),
            _element("e5", "a", "link", label="Каталог", href="https://example.com/catalog", region="nav", parent_id="e2", order=4),
            _element("e6", "main", "landmark", label="Главная", region="main", order=5),
            _element("e7", "h1", "heading", label="Тестовый лендинг", text="Тестовый лендинг", box=(80, 80, 600, 50), region="main", parent_id="e6", order=6, importance=94),
            _element("e8", "p", "text", text=long_text, box=(80, 150, 600, 100), region="main", parent_id="e6", order=7, importance=60),
            _element("e9", "p", "text", text=long_text, box=(80, 250, 600, 100), region="main", parent_id="e6", order=8, importance=60),
            _element("e10", "button", "button", label="Купить", text="Купить", box=(80, 380, 160, 48), region="main", parent_id="e6", order=9, importance=80),
            _element("e11", "img", "image", alt="Товар", box=(700, 80, 300, 300), region="main", parent_id="e6", order=10, importance=35),
            _element("e12", "form", "landmark", label="Подписка", box=(80, 500, 600, 100), region="form", parent_id="e6", order=11),
            _element("e13", "input", "field", label="Email", box=(80, 520, 300, 40), region="form", parent_id="e12", order=12, input_type="email", form_id="e12", importance=55),
            _element("e14", "footer", "landmark", label="Подвал", box=(0, 700, 1000, 100), region="footer", order=13),
            _element("e15", "a", "link", label="Политика конфиденциальности", href="https://example.com/privacy", box=(20, 720, 200, 20), region="footer", parent_id="e14", order=14),
            _element("e16", "p", "text", text="© 2026 Example. Все права защищены.", box=(20, 750, 400, 20), region="footer", parent_id="e14", order=15),
            _element("e17", "div", "container", label="Cookie", text="Мы используем cookie, чтобы улучшить сайт.", box=(0, 800, 1000, 80), region="body", order=16, style={"position": "fixed"}, classes=["cookie-banner"]),
        ]
        self.payload = {
            "schema_version": "1.0",
            "capture": {
                "tool": "SiteSnap",
                "requested_url": "https://example.com",
                "final_url": "https://example.com/",
                "http_status": 200,
                "captured_at": "2026-12-05T21:00:00+03:00",
                "browser": {"name": "chromium", "channel": "msedge", "version": "130"},
                "warnings": [],
                "console_errors": [],
                "page_errors": [],
                "dialogs": [],
                "options": {},
            },
            "page": {
                "title": "Тестовый лендинг",
                "lang": "ru",
                "description": "Страница тестового продукта с описанием преимуществ и формой подписки.",
                "canonical": "https://example.com/",
                "og": {},
                "twitter": {},
                "meta": {},
            },
            "viewport": {"width": 1000, "height": 800},
            "document": {"width": 1000, "height": 900},
            "counts": {
                "elements": len(elements),
                "headings": 1,
                "links": 4,
                "buttons": 1,
                "fields": 1,
                "forms": 1,
                "images": 1,
                "hidden_skipped": 2,
                "filtered_out": 10,
                "truncated": False,
            },
            "sections": [
                {"id": "e1", "kind": "header", "label": "Шапка", "box": _box(0, 0, 1000, 60), "element_count": 2, "text_chars": 0},
                {"id": "e2", "kind": "nav", "label": "Меню", "box": _box(0, 60, 1000, 40), "element_count": 3, "text_chars": 0},
                {"id": "e6", "kind": "main", "label": "Главная", "box": _box(0, 80, 1000, 600), "element_count": 8, "text_chars": 300},
                {"id": "e14", "kind": "footer", "label": "Подвал", "box": _box(0, 700, 1000, 100), "element_count": 3, "text_chars": 30},
            ],
            "headings": [
                {"id": "e7", "level": 1, "text": "Тестовый лендинг", "box": _box(80, 80, 600, 50), "importance": 94},
            ],
            "forms": [
                {
                    "id": "e12",
                    "label": "Подписка",
                    "action": "https://example.com/subscribe",
                    "method": "POST",
                    "box": _box(80, 500, 600, 100),
                    "fields": [
                        {"id": "e13", "label": "Email", "name": "email", "type": "email", "required": True, "placeholder": "you@example.com", "options": [], "box": _box(80, 520, 300, 40)},
                    ],
                    "buttons": [{"label": "Подписаться", "type": "submit"}],
                    "field_count": 1,
                    "has_password": False,
                },
            ],
            "standalone_fields": [],
            "links": [
                {"id": "e3", "text": "Главная", "href": "https://example.com/", "box": _box(0, 60, 100, 40), "region": "nav", "external": False},
                {"id": "e4", "text": "Каталог", "href": "https://example.com/catalog", "box": _box(100, 60, 100, 40), "region": "nav", "external": False},
                {"id": "e5", "text": "Каталог", "href": "https://example.com/catalog", "box": _box(200, 60, 100, 40), "region": "nav", "external": False},
                {"id": "e15", "text": "Политика конфиденциальности", "href": "https://example.com/privacy", "box": _box(20, 720, 200, 20), "region": "footer", "external": False},
            ],
            "images": [
                {"id": "e11", "src": "https://example.com/product.jpg", "alt": "Товар", "decorative": False, "box": _box(700, 80, 300, 300)},
            ],
            "interactive": [],
            "elements": elements,
            "resources": {"stylesheets": {}, "scripts": {}, "summary": {}},
            "structured_data": [],
            "analysis": {},
        }

    def test_semantic_digest_deduplicates_and_separates_navigation(self) -> None:
        digest, _ = build_semantic(self.payload)
        self.assertEqual(digest["url"], "https://example.com/")
        self.assertEqual(digest["title"], "Тестовый лендинг")
        self.assertGreaterEqual(digest["removed"]["duplicates"], 1)
        self.assertEqual(digest["navigation"]["primary"][0], "Главная")
        self.assertIn("Каталог", digest["navigation"]["primary"])
        self.assertNotIn("Главная", [section.get("title") for section in digest["sections"]])
        self.assertEqual(digest["sections"][0]["title"], "Тестовый лендинг")
        self.assertTrue(any("Купить" in action.get("label", "") for action in digest["key_actions"]))
        self.assertEqual(digest["forms"][0]["label"], "Подписка")

    def test_semantic_text_is_bounded_and_contains_coordinates(self) -> None:
        _, text = build_semantic(self.payload, max_chars=6000)
        self.assertLessEqual(len(text), 6000)
        self.assertIn("СМЫСЛОВОЙ СЛЕПОК СТРАНИЦЫ", text)
        self.assertIn("https://example.com/", text)
        self.assertIn("ОСНОВНЫЕ РАЗДЕЛЫ", text)
        self.assertIn("(80, 80, 600, 348)", text)
        self.assertIn("Купить", text)
        self.assertIn("ФОРМЫ И ФУНКЦИИ", text)

    def test_tight_semantic_limit_is_enforced(self) -> None:
        _, text = build_semantic(self.payload, max_chars=1200)
        self.assertLessEqual(len(text), 1200)
        self.assertIn("Описание сокращено", text)

    def test_secondary_sections_are_omitted(self) -> None:
        self.payload["elements"].extend([
            _element(
                "e18", "h2", "heading", label="References", text="References",
                box=(80, 820, 600, 30), region="main", parent_id="e6", order=17,
            ),
            _element(
                "e19", "p", "text",
                text="Reference text that must not dominate the semantic snapshot. " * 4,
                box=(80, 850, 600, 80), region="main", parent_id="e6", order=18,
            ),
        ])
        self.payload["headings"].append({
            "id": "e18", "level": 2, "text": "References",
            "box": _box(80, 820, 600, 30), "importance": 80,
        })
        digest, _ = build_semantic(self.payload)
        self.assertNotIn("References", [section.get("title") for section in digest["sections"]])
        self.assertEqual(digest["removed"]["secondary_sections"], 1)

    def test_page_type_is_structural_not_header_login_link(self) -> None:
        payload = copy.deepcopy(self.payload)
        payload["page"]["title"] = "Python (programming language) - Wikipedia"
        payload["page"]["description"] = ""
        payload["elements"] = [
            element for element in payload["elements"]
            if element["category"] not in {"heading", "text", "field", "button"}
        ]
        payload["elements"].extend([
            _element("a1", "a", "link", label="Войти", text="Войти", region="header", order=1),
            _element("a2", "h1", "heading", label="Python", text="Python", box=(80, 80, 600, 40), region="main", parent_id="e6", order=2),
            _element("a3", "p", "text", text="Long article body. " * 400, box=(80, 130, 600, 400), region="main", parent_id="e6", order=3),
            _element("a4", "h2", "heading", label="History", text="History", box=(80, 600, 600, 30), region="main", order=4),
            _element("a5", "h2", "heading", label="Design", text="Design", box=(80, 700, 600, 30), region="main", order=5),
            _element("a6", "h2", "heading", label="Libraries", text="Libraries", box=(80, 800, 600, 30), region="main", order=6),
        ])
        payload["headings"] = [
            {"id": "a2", "level": 1, "text": "Python", "box": _box(80, 80, 600, 40)},
            {"id": "a4", "level": 2, "text": "History", "box": _box(80, 600, 600, 30)},
            {"id": "a5", "level": 2, "text": "Design", "box": _box(80, 700, 600, 30)},
            {"id": "a6", "level": 2, "text": "Libraries", "box": _box(80, 800, 600, 30)},
        ]
        payload["structured_data"] = [{"type": "Article", "name": "Python"}]
        self.assertEqual(_guess_page_type(payload), "статья / энциклопедия")

        payload["elements"].append(
            _element("a7", "input", "field", label="Пароль", input_type="password", box=(80, 500, 200, 40), region="form", order=7)
        )
        self.assertEqual(_guess_page_type(payload), "страница входа / регистрации")

    def test_structure_report_contains_tree_and_forms(self) -> None:
        digest, _ = build_semantic(self.payload)
        self.payload["semantic"] = digest
        report = render_structure_txt(self.payload)
        self.assertIn("ЦИФРОВОЙ СЛЕПОК СТРАНИЦЫ", report)
        self.assertIn("ДЕРЕВО ЭЛЕМЕНТОВ", report)
        self.assertIn("e7 <h1>", report)
        self.assertIn("(80, 80, 600, 50)", report)
        self.assertIn("ФОРМЫ", report)
        self.assertIn("Подписка", report)
        self.assertIn("e15 <a>", report)

    def test_digest_is_json_serializable(self) -> None:
        digest, _ = build_semantic(self.payload)
        encoded = json.dumps(digest, ensure_ascii=False)
        self.assertIn("Тестовый лендинг", encoded)


if __name__ == "__main__":
    unittest.main()
