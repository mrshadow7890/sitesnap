from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any, Iterable
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Comment

from .semantic import build_semantic
from .utils import (
    SCHEMA_VERSION,
    VERSION,
    as_float,
    as_int,
    box_area,
    clean_text,
    clip,
)

HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
FORM_CONTROL_TAGS = {"input", "select", "textarea"}
TEXT_TAGS = {"p", "blockquote", "pre", "figcaption", "li", "dt", "dd", "th", "td", "caption", "address"}
MEDIA_TAGS = {"iframe", "video", "audio", "canvas"}
LANDMARK_TAGS = {"header", "nav", "main", "footer", "aside", "form", "dialog"}
SECTION_TAGS = {"article", "section"}
BUTTON_INPUT_TYPES = {"button", "submit", "reset", "image"}

REGION_ROLE_MAP = {
    "banner": "header",
    "navigation": "nav",
    "main": "main",
    "contentinfo": "footer",
    "complementary": "aside",
    "search": "search",
    "dialog": "dialog",
    "alertdialog": "dialog",
    "form": "form",
}

GENERIC_LABELS = {
    "div", "span", "section", "article", "main", "header", "footer",
    "nav", "aside", "form", "dialog", "container", "wrapper", "content",
    "page", "block", "row", "inner",
}

BOILERPLATE_LABELS = {
    "skip to content", "skip to main content", "skip navigation",
    "перейти к содержанию", "перейти к основному содержанию",
    "наверх", "back to top", "loading", "загрузка", "меню", "menu",
    "close", "закрыть",
}


def _meta_content(soup: BeautifulSoup, *names: str) -> str:
    for name in names:
        node = soup.find("meta", attrs={"name": name})
        if node and node.get("content"):
            return clean_text(node.get("content"))
        node = soup.find("meta", attrs={"property": name})
        if node and node.get("content"):
            return clean_text(node.get("content"))
    return ""


def _flatten_json_ld(value: Any) -> Iterable[dict[str, Any]]:
    if isinstance(value, list):
        for item in value:
            yield from _flatten_json_ld(item)
        return
    if not isinstance(value, dict):
        return
    if "@graph" in value:
        yield from _flatten_json_ld(value["@graph"])
    item_type = value.get("@type")
    if isinstance(item_type, list):
        item_type = ", ".join(str(part) for part in item_type)
    if item_type or value.get("name"):
        yield value


def parse_static_html(html: str, base_url: str) -> dict[str, Any]:
    """Extract metadata and static resource information with BeautifulSoup + lxml."""
    try:
        soup = BeautifulSoup(html, "lxml")
    except Exception:
        soup = BeautifulSoup(html, "html.parser")

    html_tag = soup.find("html")
    title = clean_text(soup.title.get_text(" ", strip=True) if soup.title else "")
    description = _meta_content(soup, "description", "og:description", "twitter:description")
    keywords = _meta_content(soup, "keywords")
    robots = _meta_content(soup, "robots")
    generator = _meta_content(soup, "generator")
    application_name = _meta_content(soup, "application-name")
    theme_color = _meta_content(soup, "theme-color")

    base_tag = soup.find("base", href=True)
    base_href = urljoin(base_url, base_tag.get("href")) if base_tag else base_url

    canonical_tag = soup.find("link", rel=lambda value: value and "canonical" in value)
    canonical = urljoin(base_href, canonical_tag.get("href")) if canonical_tag and canonical_tag.get("href") else None

    og: dict[str, str] = {}
    twitter: dict[str, str] = {}
    for node in soup.find_all("meta"):
        prop = clean_text(node.get("property") or node.get("name"))
        content = clean_text(node.get("content"))
        if not prop or not content:
            continue
        if prop.startswith("og:"):
            og[prop[3:]] = content
        elif prop.startswith("twitter:"):
            twitter[prop[8:]] = content

    favicon = None
    favicon_tag = soup.find(
        "link",
        rel=lambda value: value and any(
            "icon" in str(item).lower()
            for item in (value if isinstance(value, list) else [value])
        ),
    )
    if favicon_tag and favicon_tag.get("href"):
        favicon = urljoin(base_href, favicon_tag.get("href"))

    alternates: list[dict[str, str]] = []
    for node in soup.find_all("link", href=True):
        rel = node.get("rel") or []
        rel_text = " ".join(rel).lower() if isinstance(rel, list) else str(rel).lower()
        if "alternate" in rel_text and (node.get("hreflang") or node.get("type")):
            alternates.append({
                "href": urljoin(base_href, node.get("href")),
                "hreflang": clean_text(node.get("hreflang")),
                "type": clean_text(node.get("type")),
            })

    stylesheets: list[str] = []
    scripts: list[str] = []
    for node in soup.find_all("link", href=True):
        rel = node.get("rel") or []
        rel_text = " ".join(rel).lower() if isinstance(rel, list) else str(rel).lower()
        if "stylesheet" in rel_text:
            href = urljoin(base_href, node.get("href"))
            if href not in stylesheets:
                stylesheets.append(href)
    for node in soup.find_all("script", src=True):
        src = urljoin(base_href, node.get("src"))
        if src not in scripts:
            scripts.append(src)

    inline_script_bytes = sum(len(node.get_text() or "") for node in soup.find_all("script") if not node.get("src"))
    inline_style_bytes = sum(len(node.get_text() or "") for node in soup.find_all("style"))

    json_ld: list[dict[str, Any]] = []
    seen_structured: set[tuple[str, str]] = set()
    for node in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.I)}):
        raw = node.get_text() or node.string or ""
        if not raw.strip():
            continue
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            continue
        for item in _flatten_json_ld(parsed):
            item_type = item.get("@type")
            if isinstance(item_type, list):
                item_type = ", ".join(str(part) for part in item_type)
            name = clean_text(item.get("name") or item.get("headline"))
            if not item_type and not name:
                continue
            key = (str(item_type or ""), name)
            if key in seen_structured:
                continue
            seen_structured.add(key)
            summary = {
                "type": clean_text(item_type),
                "name": name,
                "description": clip(item.get("description"), 700),
                "url": clean_text(item.get("url") or item.get("@id")),
            }
            if len(json_ld) < 30:
                json_ld.append(summary)

    meta_values: dict[str, str] = {}
    for node in soup.find_all("meta"):
        name = clean_text(node.get("name") or node.get("property"))
        content = clean_text(node.get("content"))
        if name and content and len(meta_values) < 80:
            meta_values[name] = content

    comments = sum(1 for node in soup.find_all(string=lambda text: isinstance(text, Comment)) if str(node).strip())
    viewport_meta = _meta_content(soup, "viewport")

    return {
        "title": title,
        "lang": clean_text(html_tag.get("lang")) if html_tag else "",
        "description": description,
        "keywords": keywords,
        "robots": robots,
        "generator": generator,
        "application_name": application_name,
        "theme_color": theme_color,
        "canonical": canonical,
        "favicon": favicon,
        "base_href": base_href,
        "og": og,
        "twitter": twitter,
        "alternates": alternates[:30],
        "meta": meta_values,
        "viewport_meta": viewport_meta,
        "doctype": "html" if html.strip().lower().startswith("<!doctype html") else "",
        "charset": clean_text(soup.original_encoding or ""),
        "counts": {
            "dom_nodes": len(soup.find_all(True)),
            "links": len(soup.find_all("a", href=True)),
            "images": len(soup.find_all("img")),
            "forms": len(soup.find_all("form")),
            "scripts": len(soup.find_all("script")),
            "stylesheets": len(stylesheets),
            "comments": comments,
        },
        "stylesheets": stylesheets[:300],
        "scripts": scripts[:300],
        "inline_script_bytes": inline_script_bytes,
        "inline_style_bytes": inline_style_bytes,
        "structured_data": json_ld,
        "html_bytes": len(html.encode("utf-8")),
    }


def category_for(element: dict[str, Any]) -> str:
    tag = clean_text(element.get("tag")).lower()
    role = clean_text(element.get("role")).lower()
    input_type = clean_text(element.get("input_type")).lower()

    if tag in HEADING_TAGS or role == "heading":
        return "heading"
    if tag == "form" or role == "form":
        return "form"
    if tag == "button" or role == "button" or (tag == "input" and input_type in BUTTON_INPUT_TYPES):
        return "button"
    if tag in FORM_CONTROL_TAGS or role in {
        "textbox", "searchbox", "combobox", "checkbox", "radio",
        "switch", "slider", "spinbutton",
    }:
        return "field"
    if tag == "a" or role == "link":
        return "link"
    if tag == "img":
        return "image"
    if tag == "table" or role == "table":
        return "table"
    if tag in MEDIA_TAGS:
        return "media"
    if tag in LANDMARK_TAGS or role in {"banner", "navigation", "main", "contentinfo", "complementary", "search", "dialog", "alertdialog"}:
        return "landmark"
    if tag in TEXT_TAGS:
        return "text"
    if tag in {"article", "section", "div", "figure", "table", "tr", "fieldset", "details"}:
        return "container"
    return "container"


def _importance(element: dict[str, Any]) -> int:
    category = element["category"]
    tag = element["tag"]
    text = element.get("text") or ""
    region = element.get("region") or "body"
    box = element.get("box") if isinstance(element.get("box"), dict) else {}

    if category == "heading":
        levels = {"h1": 42, "h2": 30, "h3": 19, "h4": 11, "h5": 6, "h6": 3}
        score = 52 + levels.get(tag, 12)
    elif category == "text":
        score = 34 + min(22, len(text) / 70)
    elif category == "link":
        score = 22
    elif category == "button":
        score = 49
    elif category == "field":
        score = 40
    elif category == "image":
        score = 22
    elif category == "table":
        score = 52
    elif category == "media":
        score = 29
    elif category == "form":
        score = 52
    elif category == "landmark":
        score = 21
    else:
        score = 12

    score += min(5, box_area(box) / 60000)
    if region == "main":
        score += 13
    elif region == "article":
        score += 9
    elif region == "body":
        score += 2
    elif region == "header":
        score -= 7
    elif region == "nav":
        score -= 15
    elif region == "footer":
        score -= 30
    elif region == "dialog":
        score += 16
    elif region == "aside":
        score -= 5
    elif region == "form":
        score += 5

    if element.get("in_viewport"):
        score += 5
    if element.get("interactive"):
        score += 5
    if category == "field" and element.get("required"):
        score += 7
    if category == "button" and clean_text(element.get("type")).lower() == "submit":
        score += 7
    if category == "image" and not clean_text(element.get("alt")):
        score -= 5
    if category == "link" and not element.get("href"):
        score -= 12
    if text and len(text) <= 2 and category not in {"image", "field"}:
        score -= 12
    if clean_text(element.get("aria_hidden")).lower() == "true":
        score -= 8
    if box_area(box) < 100:
        score -= 5
    return max(0, min(100, round(score)))


def _normalize_box(value: Any) -> dict[str, float]:
    box = value if isinstance(value, dict) else {}
    return {
        "x": round(as_float(box.get("x")), 1),
        "y": round(as_float(box.get("y")), 1),
        "width": max(0.0, round(as_float(box.get("width")), 1)),
        "height": max(0.0, round(as_float(box.get("height")), 1)),
    }


def normalize_elements(raw_elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    elements: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_elements, start=1):
        if not isinstance(raw, dict):
            continue
        element = dict(raw)
        element["id"] = clean_text(element.get("id")) or f"e{index}"
        element["tag"] = clean_text(element.get("tag")).lower() or "unknown"
        element["role"] = clean_text(element.get("role")).lower() or None
        element["region"] = clean_text(element.get("region")).lower() or "body"
        element["box"] = _normalize_box(element.get("box"))
        element["text"] = clean_text(element.get("text"))
        element["label"] = clean_text(element.get("label")) or element["text"]
        element["text_length"] = len(element["text"])
        element["category"] = category_for(element)
        element["visible"] = bool(element.get("visible", True))
        element["is_overlay"] = bool(element.get("is_overlay"))
        element["interactive"] = bool(element.get("interactive"))
        element["is_landmark"] = bool(element.get("is_landmark"))
        element["parent_id"] = clean_text(element.get("parent_id")) or None
        element["landmark_id"] = clean_text(element.get("landmark_id")) or None
        element["form_id"] = clean_text(element.get("form_id")) or None
        element["classes"] = [clean_text(value) for value in (element.get("classes") or []) if clean_text(value)][:12]
        element["flags"] = [clean_text(value) for value in (element.get("flags") or []) if clean_text(value)]
        element["style"] = element.get("style") if isinstance(element.get("style"), dict) else {}
        element["depth"] = as_int(element.get("depth"))
        element["order"] = as_int(element.get("order"), index)

        position = clean_text(element["style"].get("position")).lower()
        if position in {"fixed", "sticky"} and position not in element["flags"]:
            element["flags"].append(position)
        if box_area(element["box"]) < 100 and "tiny" not in element["flags"]:
            element["flags"].append("tiny")
        if clean_text(element.get("aria_hidden")).lower() == "true" and "aria-hidden" not in element["flags"]:
            element["flags"].append("aria-hidden")

        element["importance"] = _importance(element)
        elements.append(element)

    return elements


def _children_map(elements: list[dict[str, Any]]) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    by_id = {element["id"]: element for element in elements}
    children: dict[str, list[dict[str, Any]]] = {element["id"]: [] for element in elements}
    roots: list[dict[str, Any]] = []
    for element in elements:
        parent_id = element.get("parent_id")
        if parent_id and parent_id in by_id and parent_id != element["id"]:
            children[parent_id].append(element)
        else:
            roots.append(element)
    for values in children.values():
        values.sort(key=lambda item: item.get("order", 0))
    roots.sort(key=lambda item: item.get("order", 0))
    return children, roots


def _descendants(element: dict[str, Any], children: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    stack = list(reversed(children.get(element["id"], [])))
    seen: set[str] = set()
    while stack and len(result) < 6000:
        current = stack.pop()
        if current["id"] in seen:
            continue
        seen.add(current["id"])
        result.append(current)
        stack.extend(reversed(children.get(current["id"], [])))
    return result


def _section_kind(element: dict[str, Any]) -> str | None:
    tag = element["tag"]
    role = element.get("role") or ""
    if tag in LANDMARK_TAGS:
        return tag
    if role in REGION_ROLE_MAP:
        return REGION_ROLE_MAP[role]
    if tag in SECTION_TAGS:
        return tag
    return None


def _section_label(element: dict[str, Any], descendants: list[dict[str, Any]], index: int) -> str:
    aria_label = clean_text(element.get("aria_label"))
    kind = _section_kind(element)
    if aria_label and aria_label.lower() not in GENERIC_LABELS and aria_label.lower() not in {"site-map", "mainnav", "nav"}:
        return clip(aria_label, 160)

    if kind in {"header", "footer", "aside"}:
        return {"header": "Шапка", "footer": "Подвал", "aside": "Боковая колонка"}[kind]

    if kind == "nav":
        for child in descendants:
            if child["tag"] in {"ul", "ol"} or child.get("role") in {"menubar", "menu", "list"}:
                label = clean_text(child.get("aria_label"))
                if label and label.lower() not in GENERIC_LABELS:
                    return clip(label, 160)
        return "Меню"

    if kind == "main":
        for child in descendants:
            if child["tag"] == "h1" and child.get("text"):
                return clip(child["text"], 160)
        return "Основное содержимое"

    if kind == "form":
        if clean_text(element.get("role")).lower() == "search":
            return "Поиск"
        for child in descendants:
            field_type = clean_text(child.get("input_type") or child.get("type") or child.get("tag")).lower()
            if field_type == "search":
                return "Поиск"
            if field_type == "password":
                return "Вход"
            if child.get("tag") == "textarea":
                return "Контактная форма"
        return f"Форма #{index}"

    if kind in {"article", "section", "dialog"}:
        for child in descendants:
            if child["category"] == "heading" and child.get("text"):
                return clip(child["text"], 160)
        if kind == "dialog":
            return "Диалоговое окно"

    for key in ("title", "name", "dom_id"):
        value = clean_text(element.get(key))
        if value and value.lower() not in GENERIC_LABELS:
            return clip(value, 160)
    label = clean_text(element.get("label"))
    if label and label.lower() not in GENERIC_LABELS:
        return clip(label, 160)
    return f"{kind or element['tag']} #{index}"


def build_sections(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    children, _ = _children_map(elements)
    sections: list[dict[str, Any]] = []
    seen: set[str] = set()
    for element in elements:
        kind = _section_kind(element)
        if not kind:
            continue
        descendants = _descendants(element, children)
        heading = next((child for child in descendants if child["category"] == "heading" and child.get("text")), None)
        area = box_area(element["box"])
        if as_float(element["box"].get("y")) + as_float(element["box"].get("height")) <= 0:
            continue
        if kind in {"article", "section"} and not heading and not element.get("aria_label") and area < 30000:
            continue
        if element["id"] in seen:
            continue
        seen.add(element["id"])
        sections.append({
            "id": element["id"],
            "kind": kind,
            "role": element.get("role"),
            "label": _section_label(element, descendants, len(sections) + 1),
            "heading": clip(heading.get("text"), 180) if heading else None,
            "heading_id": heading.get("id") if heading else None,
            "box": element["box"],
            "region": element.get("region"),
            "element_count": len(descendants) + 1,
            "text_chars": sum(len(child.get("text") or "") for child in descendants if child["category"] in {"heading", "text"}),
            "element_ids": [element["id"], *[child["id"] for child in descendants]][:6000],
        })

    sections.sort(key=lambda item: (as_float(item["box"].get("y")), as_float(item["box"].get("x")), item["label"]))
    return sections[:80]


def _field_payload(element: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": element["id"],
        "label": clip(element.get("label"), 180),
        "name": clean_text(element.get("name")) or None,
        "type": clean_text(element.get("input_type") or element.get("type") or element.get("tag")),
        "placeholder": clean_text(element.get("placeholder")) or None,
        "required": bool(element.get("required")),
        "disabled": bool(element.get("disabled")),
        "checked": element.get("checked"),
        "multiple": bool(element.get("multiple")),
        "box": element["box"],
        "options": element.get("options") if isinstance(element.get("options"), list) else [],
    }


def build_tables(raw_tables: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tables: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_tables, start=1):
        if not isinstance(raw, dict):
            continue
        headers = [clean_text(value) for value in (raw.get("headers") or []) if clean_text(value)]
        rows: list[list[str]] = []
        for row in raw.get("rows") or []:
            if isinstance(row, list):
                rows.append([clip(value, 500) for value in row])
        caption = clip(raw.get("caption"), 300)
        kind = clean_text(raw.get("kind")).lower() or "data"
        if kind not in {"data", "infobox", "nav"}:
            kind = "data"
        if not caption:
            caption = "Infobox" if kind == "infobox" else "Navbox" if kind == "nav" else f"Таблица #{index}"
        text = clean_text(raw.get("text")) or caption or " | ".join(headers)
        row_count = as_int(raw.get("row_count"), len(rows))
        column_count = as_int(raw.get("column_count"), max((len(row) for row in rows), default=len(headers)))
        tables.append({
            "id": raw.get("id"),
            "index": as_int(raw.get("index"), index),
            "kind": kind,
            "is_data": kind != "nav",
            "is_navbox": kind == "nav",
            "caption": caption,
            "headers": headers[:40],
            "header_row_index": as_int(raw.get("header_row_index"), -1),
            "header_row_count": as_int(raw.get("header_row_count")),
            "row_count": row_count,
            "column_count": column_count,
            "rows": rows[:8],
            "text": clip(text, 2000),
            "empty": not bool(text),
            "truncated": bool(raw.get("truncated")) or len(rows) > 8,
            "colspan_rowspan": bool(raw.get("colspan_rowspan")),
            "visible": bool(raw.get("visible")),
            "box": _normalize_box(raw.get("box")),
            "selector": clean_text(raw.get("selector")) or None,
        })
    return tables


def _attach_table_summaries(elements: list[dict[str, Any]], tables: list[dict[str, Any]]) -> None:
    by_id = {table["id"]: table for table in tables if table.get("id")}
    for element in elements:
        table = by_id.get(element["id"])
        if not table:
            continue
        element["table_kind"] = table["kind"]
        element["table_caption"] = table["caption"]
        element["table_rows"] = table["row_count"]
        element["table_columns"] = table["column_count"]
        element["text"] = table["caption"] or " | ".join(table["headers"][:4]) or table["text"]
        element["category"] = "table"
        element["importance"] = max(element["importance"], 55)


def build_forms(elements: list[dict[str, Any]]) -> dict[str, Any]:
    by_form: dict[str, list[dict[str, Any]]] = {}
    form_elements: list[dict[str, Any]] = []
    standalone_fields: list[dict[str, Any]] = []
    for element in elements:
        if element["tag"] == "form":
            form_elements.append(element)
        if element["category"] == "field":
            form_id = element.get("form_id")
            if form_id:
                by_form.setdefault(form_id, []).append(element)
            else:
                standalone_fields.append(element)

    forms: list[dict[str, Any]] = []
    for index, form in enumerate(form_elements, start=1):
        if form.get("is_overlay"):
            continue
        related = by_form.get(form["id"], [])
        fields = [_field_payload(element) for element in related]
        buttons = [
            {
                "id": element["id"],
                "label": clip(element.get("label") or element.get("text"), 180),
                "type": clean_text(element.get("type") or element.get("input_type") or "button"),
                "box": element["box"],
            }
            for element in elements
            if element.get("form_id") == form["id"] and element["category"] == "button"
        ]
        label = clean_text(form.get("aria_label"))
        if not label:
            heading = next((child for child in elements if child.get("parent_id") == form["id"] and child["category"] == "heading"), None)
            label = clean_text(heading.get("text")) if heading else ""
        if not label:
            label = clean_text(form.get("name") or form.get("dom_id") or form.get("title"))
        if not label:
            field_types = {clean_text(field.get("type")).lower() for field in fields}
            if clean_text(form.get("role")).lower() == "search" or "search" in field_types:
                label = "Поиск"
            elif "password" in field_types:
                label = "Вход"
            elif any(clean_text(field.get("type")).lower() == "textarea" for field in fields):
                label = "Контактная форма"
        if not label:
            label = f"Форма #{index}"
        if not fields and not buttons:
            continue
        forms.append({
            "id": form["id"],
            "label": clip(label, 180),
            "name": clean_text(form.get("name")) or None,
            "action": form.get("action"),
            "method": clean_text(form.get("method") or "get").upper(),
            "enctype": form.get("enctype"),
            "box": form["box"],
            "fields": fields,
            "buttons": buttons,
            "field_count": len(fields),
            "has_password": any(field["type"] == "password" for field in fields),
            "is_search": any(field["type"] == "search" for field in fields),
        })

    forms.sort(key=lambda item: (as_float(item["box"].get("y")), as_float(item["box"].get("x"))))
    return {
        "forms": forms,
        "standalone_fields": [_field_payload(element) for element in standalone_fields],
    }


def build_headings(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    headings: list[dict[str, Any]] = []
    for element in elements:
        if element["category"] != "heading":
            continue
        text = clean_text(element.get("text") or element.get("label"))
        if not text:
            continue
        tag = element["tag"]
        if tag in HEADING_TAGS:
            level = int(tag[1])
        else:
            level = as_int(element.get("aria_level"), 2)
            level = min(6, max(1, level))
        headings.append({
            "id": element["id"],
            "level": level,
            "text": clip(text, 240),
            "box": element["box"],
            "section_id": element.get("landmark_id"),
            "importance": element["importance"],
        })
    headings.sort(key=lambda item: (as_float(item["box"].get("y")), as_float(item["box"].get("x"))))
    return headings


def build_links(elements: list[dict[str, Any]], page_url: str) -> list[dict[str, Any]]:
    page_host = (urlparse(page_url).hostname or "").lower()
    links: list[dict[str, Any]] = []
    for element in elements:
        if element["category"] != "link":
            continue
        href = clean_text(element.get("href")) or None
        text = clean_text(element.get("text") or element.get("label"))
        if not text and not href:
            continue
        host = ""
        if href:
            try:
                host = (urlparse(href).hostname or "").lower()
            except ValueError:
                host = ""
        links.append({
            "id": element["id"],
            "text": clip(text, 220),
            "href": href,
            "box": element["box"],
            "region": element.get("region"),
            "external": bool(host and page_host and host != page_host),
            "target": element.get("target"),
            "rel": element.get("rel"),
            "importance": element["importance"],
        })
    links.sort(key=lambda item: (as_float(item["box"].get("y")), as_float(item["box"].get("x"))))
    return links[:4000]


def build_images(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    images: list[dict[str, Any]] = []
    for element in elements:
        if element["tag"] != "img":
            continue
        src = clean_text(element.get("current_src") or element.get("src")) or None
        alt = clean_text(element.get("alt"))
        images.append({
            "id": element["id"],
            "src": src,
            "alt": clip(alt, 400),
            "alt_source": element.get("alt_source"),
            "decorative": not bool(alt),
            "box": element["box"],
            "natural_width": as_int(element.get("natural_width")),
            "natural_height": as_int(element.get("natural_height")),
            "loading": clean_text(element.get("loading")) or None,
        })
    images.sort(key=lambda item: (as_float(item["box"].get("y")), as_float(item["box"].get("x"))))
    return images[:1500]


def build_interactive(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for element in elements:
        if element["category"] not in {"button", "field"}:
            continue
        items.append({
            "id": element["id"],
            "kind": element["category"],
            "label": clip(element.get("label") or element.get("text"), 180),
            "type": clean_text(element.get("input_type") or element.get("type") or element["tag"]),
            "region": element.get("region"),
            "box": element["box"],
            "href": element.get("href"),
            "required": bool(element.get("required")),
            "importance": element["importance"],
        })
    items.sort(key=lambda item: (-item["importance"], as_float(item["box"].get("y"))))
    return items[:1500]


def _network_summary(network: dict[str, Any]) -> dict[str, Any]:
    responses = network.get("responses") if isinstance(network.get("responses"), list) else []
    by_type = Counter()
    failed_by_type = Counter()
    for response in responses:
        if not isinstance(response, dict):
            continue
        by_type[clean_text(response.get("resource_type")) or "other"] += 1
    for failure in network.get("failed") or []:
        if isinstance(failure, dict):
            failed_by_type[clean_text(failure.get("resource_type")) or "other"] += 1
    return {
        "total_responses": len(responses),
        "by_type": dict(sorted(by_type.items())),
        "failed_total": sum(failed_by_type.values()),
        "failed_by_type": dict(sorted(failed_by_type.items())),
        "truncated": bool(network.get("truncated")),
    }


def _merge_page_meta(extracted: dict[str, Any], static: dict[str, Any], headings: list[dict[str, Any]]) -> dict[str, Any]:
    title = clean_text(extracted.get("title")) or static.get("title") or ""
    if not title and headings:
        title = headings[0]["text"]
    description = (
        static.get("description")
        or clean_text((static.get("og") or {}).get("description"))
        or clean_text((static.get("twitter") or {}).get("description"))
    )
    canonical = static.get("canonical") or clean_text(extracted.get("url")) or None
    return {
        "title": clip(title, 300),
        "lang": clean_text(extracted.get("lang")) or static.get("lang") or "",
        "description": clip(description, 900),
        "canonical": canonical,
        "site_name": clean_text(static.get("og", {}).get("site_name")) or clean_text(static.get("application_name")) or None,
        "robots": static.get("robots") or None,
        "keywords": static.get("keywords") or None,
        "theme_color": static.get("theme_color") or None,
        "favicon": static.get("favicon"),
        "og": static.get("og") or {},
        "twitter": static.get("twitter") or {},
        "h1": headings[0]["text"] if headings and headings[0]["level"] == 1 else None,
        "meta": static.get("meta") or {},
    }


def _counts(elements: list[dict[str, Any]], extracted: dict[str, Any], forms: dict[str, Any], tables: list[dict[str, Any]]) -> dict[str, Any]:
    categories = Counter(element["category"] for element in elements)
    tags = Counter(element["tag"] for element in elements)
    return {
        "elements": len(elements),
        "visible": sum(1 for element in elements if element.get("visible")),
        "by_category": dict(sorted(categories.items())),
        "by_tag": dict(sorted(tags.items())),
        "headings": categories.get("heading", 0),
        "links": categories.get("link", 0),
        "buttons": categories.get("button", 0),
        "fields": categories.get("field", 0),
        "images": tags.get("img", 0),
        "forms": len(forms.get("forms") or []),
        "tables": len(tables),
        "data_tables": sum(1 for table in tables if table.get("is_data")),
        "nav_tables": sum(1 for table in tables if table.get("kind") == "nav"),
        "infobox_tables": sum(1 for table in tables if table.get("kind") == "infobox"),
        "empty_tables": sum(1 for table in tables if table.get("empty")),
        "iframes": tags.get("iframe", 0),
        "fixed": sum(1 for element in elements if "fixed" in element.get("flags", [])),
        "sticky": sum(1 for element in elements if "sticky" in element.get("flags", [])),
        "dom_nodes_scanned": as_int((extracted.get("stats") or {}).get("dom_nodes")),
        "hidden_skipped": as_int((extracted.get("stats") or {}).get("hidden_skipped")),
        "filtered_out": as_int((extracted.get("stats") or {}).get("filtered_out")),
        "truncated": bool((extracted.get("stats") or {}).get("truncated")),
    }


def build_payload(
    *,
    requested_url: str,
    capture: dict[str, Any],
    static: dict[str, Any],
    semantic_limit: int = 18000,
) -> tuple[dict[str, Any], str]:
    extracted = capture.get("extracted") or {}
    elements = normalize_elements(extracted.get("elements") or [])
    tables = build_tables(extracted.get("tables") or [])
    _attach_table_summaries(elements, tables)
    sections = build_sections(elements)
    headings = build_headings(elements)
    forms = build_forms(elements)
    form_ids_with_content = {form["id"] for form in forms.get("forms") or []}
    sections = [
        section for section in sections
        if section.get("kind") != "form" or section.get("id") in form_ids_with_content
    ]
    page = _merge_page_meta(extracted, static, headings)
    links = build_links(elements, capture.get("final_url") or requested_url)
    images = build_images(elements)
    interactive = build_interactive(elements)
    counts = _counts(elements, extracted, forms, tables)

    runtime_styles = (extracted.get("inline") or {}).get("stylesheets") or []
    runtime_scripts = (extracted.get("inline") or {}).get("scripts") or []
    network = capture.get("network") or {}
    resources = {
        "stylesheets": {
            "static_urls": static.get("stylesheets") or [],
            "runtime": runtime_styles[:300],
            "inline_bytes": as_int(static.get("inline_style_bytes")),
            "runtime_inline_bytes": as_int((extracted.get("inline") or {}).get("style_bytes")),
        },
        "scripts": {
            "static_urls": static.get("scripts") or [],
            "runtime": runtime_scripts[:300],
            "inline_bytes": as_int(static.get("inline_script_bytes")),
        },
        "network": network,
        "summary": _network_summary(network),
    }

    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "capture": {
            "tool": "SiteSnap",
            "version": VERSION,
            "captured_at": capture.get("captured_at"),
            "requested_url": requested_url,
            "final_url": capture.get("final_url"),
            "http_status": capture.get("http_status"),
            "duration_seconds": capture.get("duration_seconds"),
            "browser": capture.get("browser"),
            "warnings": capture.get("warnings") or [],
            "console_errors": capture.get("console_errors") or [],
            "page_errors": capture.get("page_errors") or [],
            "dialogs": capture.get("dialogs") or [],
            "options": capture.get("options") or {},
        },
        "page": page,
        "html": {
            "saved_as": "page.html",
            "bytes": as_int(static.get("html_bytes")),
            "static_dom_nodes": as_int((static.get("counts") or {}).get("dom_nodes")),
            "rendered_dom_nodes": counts.get("dom_nodes_scanned"),
            "inline_style_bytes": as_int(static.get("inline_style_bytes")),
            "inline_script_bytes": as_int(static.get("inline_script_bytes")),
        },
        "viewport": extracted.get("viewport") or {},
        "document": extracted.get("document") or {},
        "scroll": capture.get("scroll") or (extracted.get("stats") or {}).get("scroll") or {},
        "image_health": capture.get("image_health") or {},
        "resources": resources,
        "structured_data": static.get("structured_data") or [],
        "counts": counts,
        "headings": headings,
        "sections": sections,
        "tables": tables,
        "forms": forms.get("forms") or [],
        "standalone_fields": forms.get("standalone_fields") or [],
        "interactive": interactive,
        "links": links,
        "images": images,
        "elements": elements,
        "extraction": extracted.get("stats") or {},
        "analysis": {
            "importance_model": "heuristic-v1",
            "section_count": len(sections),
            "heading_count": len(headings),
            "link_count": len(links),
            "image_count": len(images),
            "table_count": len(tables),
            "compression": "semantic-v1",
        },
    }

    digest, semantic_text = build_semantic(payload, max_chars=semantic_limit)
    payload["semantic"] = digest
    payload["analysis"]["page_type"] = digest.get("page_type")
    payload["analysis"]["compression_ratio"] = (digest.get("stats") or {}).get("compression_ratio")
    return payload, semantic_text
