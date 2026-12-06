from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable

from .utils import as_float, as_int, box_area, clean_text, clip, format_box, format_number

BOILERPLATE_RE = re.compile(
    r"^(skip to (main )?content|skip navigation|перейти к (основному )?содержанию|"
    r"наверх|back to top|loading|загрузка|меню|menu|закрыть|close)$",
    re.I,
)
COOKIE_RE = re.compile(
    r"(we use cookies|this (web)?site uses cookies|используем файлы cookie|"
    r"используем cookie|согласие на использование cookie|cookie consent|"
    r"принять все cookie|accept all cookies)",
    re.I,
)
COPYRIGHT_RE = re.compile(r"(©|all rights reserved|все права защищены|copyright\s+©?)", re.I)
SOCIAL_LABELS = {
    "facebook", "instagram", "twitter", "x", "linkedin", "youtube",
    "telegram", "vk", "вконтакте", "tiktok", "pinterest", "whatsapp",
}
CTA_RE = re.compile(
    r"(купить|заказать|оформить|подробнее|начать|попробовать|связаться|"
    r"записаться|скачать|подписаться|отправить|войти|регистрац|"
    r"buy|order|get started|learn more|contact|sign up|subscribe|download|"
    r"start free|request a demo|book a demo)",
    re.I,
)
COMMERCE_ACTION_RE = re.compile(
    r"(add to cart|buy now|в корзину|купить|оформить заказ|checkout|корзина|cart\b)",
    re.I,
)
PRICE_RE = re.compile(r"([$€£₽]\s?\d|\d[\d\s.,]*\s?(₽|руб\.?|usd|eur|доллар))", re.I)
COMMUNITY_RE = re.compile(
    r"(community|psf|foundation|events|news|forum|сообщество|новости|события|форум)",
    re.I,
)
SECONDARY_SECTION_RE = re.compile(
    r"^(references|external links|see also|further reading|bibliography|notes|"
    r"примечания|ссылки|литература|источники|смотри также)$",
    re.I,
)
DOCS_RE = re.compile(r"(документац|documentation|api reference|руководств|developer|docs\b)", re.I)


def _label(element: dict[str, Any]) -> str:
    return clean_text(element.get("label") or element.get("text"))


def _text(element: dict[str, Any]) -> str:
    return clean_text(element.get("text"))


def _region(element: dict[str, Any]) -> str:
    return clean_text(element.get("region")).lower() or "body"


def _is_above_document(element: dict[str, Any]) -> bool:
    box = element.get("box") or {}
    return (
        as_float(box.get("y")) + as_float(box.get("height")) <= 0
        or as_float(box.get("x")) + as_float(box.get("width")) <= 0
    )


def _is_visible(element: dict[str, Any]) -> bool:
    return bool(element.get("visible", True)) and box_area(element.get("box")) > 0 and not _is_above_document(element)


def _union_box(items: Iterable[dict[str, Any]]) -> dict[str, float] | None:
    boxes = [item.get("box") for item in items if isinstance(item.get("box"), dict)]
    boxes = [box for box in boxes if as_float(box.get("width")) > 0 and as_float(box.get("height")) > 0]
    if not boxes:
        return None
    left = min(as_float(box.get("x")) for box in boxes)
    top = min(as_float(box.get("y")) for box in boxes)
    right = max(as_float(box.get("x")) + as_float(box.get("width")) for box in boxes)
    bottom = max(as_float(box.get("y")) + as_float(box.get("height")) for box in boxes)
    return {
        "x": round(left, 1),
        "y": round(top, 1),
        "width": round(right - left, 1),
        "height": round(bottom - top, 1),
    }


def _dedupe_links(links: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for link in links:
        text = clean_text(link.get("text") or link.get("label"))
        href = clean_text(link.get("href"))
        if not text or BOILERPLATE_RE.match(text):
            continue
        key = (text.casefold(), href.split("#", 1)[0])
        if key in seen:
            continue
        seen.add(key)
        result.append(link)
    return result


def _guess_page_type(payload: dict[str, Any]) -> str:
    page = payload.get("page") or {}
    counts = payload.get("counts") or {}
    elements = payload.get("elements") or []
    headings = payload.get("headings") or []
    title = clean_text(page.get("title"))
    description = clean_text(page.get("description"))
    labels = " ".join(
        clean_text(element.get("text") or element.get("label"))
        for element in elements[:120]
        if element.get("category") in {"heading", "text"}
    )
    combined = f"{title} {description} {labels}"[:6000]
    fields = [element for element in elements if element.get("category") == "field"]
    links = [element for element in elements if element.get("category") == "link"]
    buttons = [element for element in elements if element.get("category") == "button"]
    action_text = " ".join(
        clean_text(element.get("text") or element.get("label"))
        for element in [*buttons, *links]
    )
    heading_text = " ".join(clean_text(heading.get("text")) for heading in headings[:3])
    title_head = f"{title} {description} {heading_text}"
    h1_count = sum(1 for heading in headings if as_int(heading.get("level")) == 1)
    h2_count = sum(1 for heading in headings if as_int(heading.get("level")) == 2)
    article_tag = any(clean_text(element.get("tag")).lower() == "article" for element in elements)
    schema_types = " ".join(
        clean_text(item.get("type")).lower()
        for item in payload.get("structured_data") or []
        if isinstance(item, dict)
    )
    main_text_chars = sum(
        len(clean_text(element.get("text")))
        for element in elements
        if element.get("category") in {"heading", "text"}
        and _region(element) in {"main", "article", "body"}
    )
    main_section = next(
        (section for section in payload.get("sections") or [] if section.get("kind") == "main"),
        None,
    )
    main_box = main_section.get("box") if main_section else None

    def inside_main(element: dict[str, Any]) -> bool:
        if not main_box:
            return True
        box = element.get("box") or {}
        left = as_float(main_box.get("x"))
        top = as_float(main_box.get("y"))
        right = left + as_float(main_box.get("width"))
        bottom = top + as_float(main_box.get("height"))
        center_x = as_float(box.get("x")) + as_float(box.get("width")) / 2
        center_y = as_float(box.get("y")) + as_float(box.get("height")) / 2
        return left <= center_x <= right and top <= center_y <= bottom

    password_in_main = any(
        clean_text(field.get("input_type") or field.get("type")).lower() == "password"
        and inside_main(field)
        for field in fields
    )
    commerce_score = 0
    if COMMERCE_ACTION_RE.search(action_text):
        commerce_score += 2
    if PRICE_RE.search(combined[:3000]):
        commerce_score += 1

    if password_in_main:
        return "страница входа / регистрации"
    if commerce_score >= 2:
        if any(clean_text(link.get("text")).lower() in {"каталог", "catalog", "shop", "магазин"} for link in links):
            return "каталог / интернет-магазин"
        return "коммерческая страница / карточка товара"
    if DOCS_RE.search(title_head) and h2_count >= 2:
        return "документация / справочный раздел"
    if h1_count == 1 and main_text_chars >= 4000 and (
        h2_count >= 3 or article_tag or "article" in schema_types
    ):
        return "статья / энциклопедия"
    if article_tag and h2_count >= 2:
        return "статья / публикация"
    nav_text = " ".join(
        clean_text(link.get("text") or link.get("label"))
        for link in links if _region(link) == "nav"
    )
    if COMMUNITY_RE.search(f"{title_head} {nav_text}") and len(links) >= 8:
        return "портал / сообщество"
    if as_int(counts.get("forms")) >= 1 and as_int(counts.get("fields")) >= 3:
        return "сервисная страница с формой"
    if any(CTA_RE.search(clean_text(element.get("text") or element.get("label"))) for element in buttons):
        return "лендинг / презентационная страница"
    return "информационная страница"


def _build_summary(payload: dict[str, Any], page_type: str) -> str:
    page = payload.get("page") or {}
    description = clean_text(page.get("description"))
    if description and len(description) >= 40 and not COOKIE_RE.search(description):
        return clip(description, 700)

    headings = payload.get("headings") or []
    h1_heading = next((item for item in headings if item.get("level") == 1), None)
    h1 = clean_text(h1_heading.get("text")) if h1_heading else ""
    h1_id = h1_heading.get("id") if h1_heading else None
    h1_order = None
    for element in payload.get("elements") or []:
        if element.get("id") == h1_id:
            h1_order = as_int(element.get("order"), 0)
            break

    candidates: list[dict[str, Any]] = []
    for element in payload.get("elements") or []:
        if element.get("category") != "text" or _region(element) not in {"main", "article", "body"}:
            continue
        if element.get("is_overlay"):
            continue
        text = _text(element)
        if len(text) >= 80 and not COOKIE_RE.search(text) and clean_text(element.get("tag")) not in {"td", "th", "pre"}:
            candidates.append(element)

    paragraph_candidates = [element for element in candidates if clean_text(element.get("tag")) == "p"]
    if h1_order is not None:
        after_h1 = [element for element in paragraph_candidates if as_int(element.get("order"), 0) > h1_order]
        paragraph_candidates = after_h1 or paragraph_candidates
    paragraph_candidates.sort(key=lambda element: as_int(element.get("order"), 0))
    first_text = _text(paragraph_candidates[0]) if paragraph_candidates else (_text(candidates[0]) if candidates else "")
    if h1 and first_text:
        return clip(f"{h1}. {first_text}", 700)
    if h1:
        return clip(f"{h1}. {page_type.capitalize()}.", 700)
    if first_text:
        return clip(first_text, 700)
    title = clean_text(page.get("title"))
    return clip(title or "Описание страницы недоступно.", 700)


def _is_cookie_overlay(element: dict[str, Any]) -> bool:
    text = " ".join([_label(element), _text(element)])
    if not COOKIE_RE.search(text):
        return False
    tokens = " ".join([
        clean_text(element.get("selector")),
        " ".join(element.get("classes") or []),
        clean_text(element.get("dom_id")),
    ])
    position = clean_text((element.get("style") or {}).get("position")).lower()
    return (
        _region(element) == "dialog"
        or position in {"fixed", "sticky"}
        or bool(re.search(r"(cookie|consent|gdpr)", tokens, re.I))
    )


def _noise_reason(element: dict[str, Any], seen: set[tuple[str, str]]) -> str | None:
    category = element.get("category")
    text = _text(element)
    label = _label(element)
    href = clean_text(element.get("href"))
    region = _region(element)
    signals = f"{text} {label}"

    if category in {"heading", "text"} and BOILERPLATE_RE.match(text or label):
        return "boilerplate"
    if category == "link" and _label(element).casefold() in SOCIAL_LABELS and region in {"header", "footer", "nav"}:
        return "social"
    if category in {"text", "link"} and COPYRIGHT_RE.search(signals):
        return "copyright"
    if _is_cookie_overlay(element):
        return "overlay"
    if category == "image" and not clean_text(element.get("alt")):
        return "decorative"
    if category == "image" and not clean_text(element.get("current_src") or element.get("src")):
        return "empty"

    if category in {"heading", "text"}:
        value = (text or label).casefold()
        if not value:
            return "empty"
        key = ("text", value)
    elif category in {"link", "button"}:
        value = (label or text).casefold()
        if not value:
            return "empty"
        key = (category, value + "\u0000" + href.split("#", 1)[0])
    elif category == "image":
        value = clean_text(element.get("current_src") or element.get("src")).casefold()
        if not value:
            return "empty"
        key = ("image", value)
    else:
        return None

    if key in seen:
        return "duplicate"
    seen.add(key)
    return None


def _is_action_link(element: dict[str, Any]) -> bool:
    text = _label(element)
    tokens = " ".join(element.get("classes") or []) + " " + clean_text(element.get("dom_id"))
    return bool(CTA_RE.search(text) or re.search(r"(btn|button|cta|action)", tokens, re.I))


def _assign_blocks(
    content: list[dict[str, Any]],
    section_level: int = 2,
    code_parents: set[str] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    code_parents = code_parents or set()
    blocks: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    order = 0

    def start(heading: dict[str, Any] | None) -> dict[str, Any]:
        nonlocal order
        order += 1
        return {
            "order": order,
            "heading": heading,
            "level": as_int(heading.get("aria_level"), 1) if heading else 0,
            "items": [],
            "box_items": [],
            "summary_parts": [],
            "points": [],
            "actions": [],
            "links": [],
            "images": [],
            "text_chars": 0,
            "skip": False,
        }

    def finalize(block: dict[str, Any] | None) -> None:
        if not block or block.get("skip"):
            return
        if not block["heading"] and not block["summary_parts"] and not block["points"] and not block["actions"]:
            return
        blocks.append(block)

    for element in content:
        category = element.get("category")
        if category == "heading" and _text(element):
            level = 1
            tag = clean_text(element.get("tag")).lower()
            if re.fullmatch(r"h[1-6]", tag):
                level = int(tag[1])
            else:
                level = max(1, min(6, as_int(element.get("aria_level"), 2)))
            if level <= section_level or current is None:
                heading_text = _text(element)
                if SECONDARY_SECTION_RE.match(heading_text):
                    finalize(current)
                    current = start(element)
                    current["level"] = level
                    current["box_items"].append(element)
                    current["skip"] = True
                    continue
                if current is None:
                    current = start(element)
                    current["level"] = level
                    current["box_items"].append(element)
                elif current["heading"] is None and len(current["summary_parts"]) <= 2 and not current["actions"]:
                    current["heading"] = element
                    current["level"] = level
                    current["box_items"].insert(0, element)
                else:
                    finalize(current)
                    current = start(element)
                    current["level"] = level
                    current["box_items"].append(element)
            else:
                current["points"].append(f"{_text(element)}")
                current["box_items"].append(element)
            continue

        if current is None:
            current = start(None)
        if current.get("skip"):
            continue
        if element.get("id") in code_parents:
            continue
        current["box_items"].append(element)

        if category in {"text"}:
            text = _text(element)
            if len(text) < 12:
                continue
            if clean_text(element.get("tag")) == "pre":
                current["points"].append("Пример кода: " + clip(text, 220))
                current["text_chars"] += min(len(text), 220)
                continue
            if clean_text(element.get("tag")) in {"li", "dt", "dd", "td", "th"} or len(text) < 180:
                if text.casefold() not in {point.casefold() for point in current["points"]}:
                    current["points"].append(text)
                    current["text_chars"] += len(text)
            else:
                if len(current["summary_parts"]) < 3:
                    current["summary_parts"].append(text)
                    current["text_chars"] += len(text)
        elif category == "button":
            label = _label(element)
            if label and label.casefold() not in {item["label"].casefold() for item in current["actions"]}:
                current["actions"].append({
                    "id": element.get("id"),
                    "label": clip(label, 160),
                    "kind": "button",
                    "box": element.get("box"),
                    "href": element.get("href"),
                })
        elif category == "link":
            label = _label(element)
            if not label:
                continue
            if _is_action_link(element) or element.get("importance", 0) >= 55:
                current["links"].append({
                    "id": element.get("id"),
                    "label": clip(label, 160),
                    "href": element.get("href"),
                    "box": element.get("box"),
                })
        elif category == "image":
            alt = clean_text(element.get("alt"))
            if alt:
                current["images"].append({
                    "alt": clip(alt, 200),
                    "box": element.get("box"),
                })

    finalize(current)
    for block in blocks:
        block["summary"] = clip(" ".join(block["summary_parts"]), 900)
        block["points"] = [clip(point, 260) for point in _unique(block["points"])][:7]
        block["actions"] = block["actions"][:6]
        block["links"] = block["links"][:5]
        block["images"] = block["images"][:4]
        block["box"] = _union_box(block["box_items"])
        if not block["box"] and block["heading"]:
            block["box"] = block["heading"].get("box")
        max_importance = max(
            [block["heading"].get("importance", 0)] if block["heading"] else [0]
        )
        block["score"] = (
            max_importance
            + min(35, block["text_chars"] / 110)
            + min(20, len(block["actions"]) * 4)
            + min(10, len(block["points"]))
        )

    omitted = 0
    if len(blocks) > 12:
        selected = sorted(sorted(blocks, key=lambda item: item["score"], reverse=True)[:12], key=lambda item: item["order"])
        omitted = len(blocks) - len(selected)
        blocks = selected
    return blocks, omitted


def _unique(values: Iterable[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        key = value.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(value)
    return result


def _build_navigation(payload: dict[str, Any]) -> dict[str, Any]:
    elements = payload.get("elements") or []
    sections = {section["id"]: section for section in payload.get("sections") or []}
    nav_links = [
        element for element in elements
        if element.get("category") == "link"
        and _region(element) == "nav"
        and _is_visible(element)
        and not element.get("is_overlay")
    ]
    if not nav_links:
        nav_links = [
            element for element in elements
            if element.get("category") == "link"
            and _region(element) == "header"
            and _is_visible(element)
            and as_int(element.get("importance")) >= 25
            and box_area(element.get("box")) >= 1200
        ][:12]
    groups: dict[str, list[dict[str, Any]]] = {}
    for link in nav_links:
        landmark = clean_text(link.get("landmark_id")) or "page"
        groups.setdefault(landmark, []).append(link)

    rendered_groups: list[dict[str, Any]] = []
    for landmark, links in groups.items():
        unique = _dedupe_links(links)
        if not unique:
            continue
        section = sections.get(landmark) or {}
        label = clean_text(section.get("label")) or ("Меню" if _region(unique[0]) == "nav" else "Шапка")
        items = [
            {"text": clip(clean_text(link.get("text") or link.get("label")), 100), "href": link.get("href")}
            for link in unique
        ]
        rendered_groups.append({
            "label": clip(label, 120),
            "items": items[:30],
            "total": len(items),
        })

    rendered_groups.sort(key=lambda group: (0 if group["label"].lower() in {"меню", "шапка"} else 1, -group["total"]))
    rendered_groups = rendered_groups[:5]

    footer_links = _dedupe_links([
        element for element in elements
        if element.get("category") == "link" and _region(element) == "footer" and _is_visible(element)
    ])
    priority = re.compile(r"(о компании|about|контакт|contact|помощ|support|достав|shipping|оплат|payment|возврат|refund|гаранти|warranty)", re.I)
    footer_links.sort(key=lambda link: (0 if priority.search(_label(link)) else 1, as_float((link.get("box") or {}).get("y"))))
    footer = [
        {"text": clip(_label(link), 120), "href": link.get("href")}
        for link in footer_links
    ]
    return {
        "groups": rendered_groups,
        "primary": [item["text"] for group in rendered_groups for item in group["items"]][:35],
        "footer": footer[:12],
        "footer_total": len(footer),
        "nav_links_total": len(nav_links),
    }


def _build_forms(payload: dict[str, Any]) -> list[dict[str, Any]]:
    forms: list[dict[str, Any]] = []
    for form in payload.get("forms") or []:
        fields: list[dict[str, Any]] = []
        for field in form.get("fields") or []:
            fields.append({
                "label": clip(clean_text(field.get("label")) or clean_text(field.get("name")) or clean_text(field.get("type")), 120),
                "type": clean_text(field.get("type")) or "text",
                "required": bool(field.get("required")),
                "placeholder": clip(clean_text(field.get("placeholder")), 120) or None,
                "options": len(field.get("options") or []),
                "box": field.get("box"),
            })
        buttons = [
            {"label": clip(clean_text(button.get("label")), 120), "type": clean_text(button.get("type"))}
            for button in form.get("buttons") or []
            if clean_text(button.get("label"))
        ]
        forms.append({
            "label": clip(clean_text(form.get("label")) or "Форма", 140),
            "action": form.get("action"),
            "method": form.get("method"),
            "field_count": len(fields),
            "fields": fields[:12],
            "buttons": buttons[:6],
            "has_password": bool(form.get("has_password")),
            "box": form.get("box"),
        })

    standalone = payload.get("standalone_fields") or []
    if standalone:
        forms.append({
            "label": "Поля вне формы",
            "action": None,
            "method": None,
            "field_count": len(standalone),
            "fields": [
                {
                    "label": clip(clean_text(field.get("label")) or clean_text(field.get("name")) or clean_text(field.get("type")), 120),
                    "type": clean_text(field.get("type")) or "text",
                    "required": bool(field.get("required")),
                    "placeholder": clip(clean_text(field.get("placeholder")), 120) or None,
                    "options": len(field.get("options") or []),
                    "box": field.get("box"),
                }
                for field in standalone[:8]
            ],
            "buttons": [],
            "has_password": any(clean_text(field.get("type")) == "password" for field in standalone),
            "box": _union_box(standalone),
        })
    return forms


def _build_capabilities(payload: dict[str, Any], navigation: dict[str, Any], overlays: list[dict[str, Any]]) -> list[str]:
    elements = payload.get("elements") or []
    fields = [
        element for element in elements
        if element.get("category") == "field" and _is_visible(element) and not element.get("is_overlay")
    ]
    buttons = [
        element for element in elements
        if element.get("category") == "button" and _is_visible(element) and not element.get("is_overlay")
    ]
    texts = " ".join(_label(element) + " " + _text(element) for element in elements[:500]).lower()
    links = [element for element in elements if element.get("category") == "link"]
    capabilities: list[str] = []

    if (navigation.get("primary") or navigation.get("footer")) and "Навигация по разделам" not in capabilities:
        capabilities.append("Навигация по разделам")
    if any(clean_text(field.get("input_type") or field.get("type")).lower() == "search" or "поиск" in _label(field).lower() or "search" in _label(field).lower() for field in fields):
        capabilities.append("Поиск по сайту")
    if any(clean_text(field.get("input_type") or field.get("type")).lower() == "password" for field in fields):
        capabilities.append("Вход / авторизация")
    if re.search(r"(корзин|cart|checkout|оформ|купить|buy now|add to cart)", texts):
        capabilities.append("Покупка / корзина")
    if sum(1 for field in fields if clean_text(field.get("tag")) in {"select"} or clean_text(field.get("input_type")) in {"checkbox", "radio"}) >= 2:
        capabilities.append("Фильтрация / выбор параметров")
    if any(clean_text(field.get("input_type")).lower() == "email" for field in fields) and re.search(r"(подпис|subscribe|newsletter|рассылк)", texts):
        capabilities.append("Подписка / рассылка")
    if any(clean_text(field.get("tag")) == "textarea" for field in fields):
        capabilities.append("Отправка сообщения / контактная форма")
    if any(clean_text(field.get("input_type")).lower() == "file" for field in fields):
        capabilities.append("Загрузка файлов")
    if (payload.get("page") or {}).get("alternates"):
        capabilities.append("Переключение языка / региональные версии")
    if sum(1 for element in elements if element.get("tag") == "img") >= 6:
        capabilities.append("Медиагалерея / изображения")
    if any(element.get("tag") in {"video", "audio", "iframe"} for element in elements):
        capabilities.append("Видео / встроенный медиаконтент")
    if any(re.search(r"^(next|prev|next page|следующая|предыдущая|далее|назад)$", _label(link), re.I) for link in links):
        capabilities.append("Постраничная навигация")
    if overlays:
        capabilities.append("Модальные окна / запрос согласия")
    if any(re.search(r"(чат|chat|support|поддержк)", _label(button) + " " + _text(button), re.I) for button in buttons):
        capabilities.append("Онлайн-чат / поддержка")
    return capabilities[:12]


def _build_key_actions(payload: dict[str, Any]) -> list[dict[str, Any]]:
    elements = payload.get("elements") or []
    actions: list[dict[str, Any]] = []
    seen: set[str] = set()
    for element in elements:
        if element.get("category") == "button":
            label = _label(element)
            if element.get("is_overlay"):
                continue
            if not label or label.casefold() in seen or BOILERPLATE_RE.match(label):
                continue
            if _region(element) == "dialog" and re.fullmatch(
                r"(принять|принять все|accept( all)?|согласен|agree|закрыть|close|×)",
                label,
                re.I,
            ):
                continue
            if _is_cookie_overlay(element):
                continue
            seen.add(label.casefold())
            actions.append({
                "label": clip(label, 160),
                "kind": "button",
                "box": element.get("box"),
                "region": _region(element),
                "importance": element.get("importance", 0),
            })
        elif element.get("category") == "link" and _is_action_link(element):
            if element.get("is_overlay") or _region(element) in {"nav", "footer"}:
                continue
            label = _label(element)
            if not label or label.casefold() in seen:
                continue
            seen.add(label.casefold())
            actions.append({
                "label": clip(label, 160),
                "kind": "link",
                "box": element.get("box"),
                "region": _region(element),
                "importance": element.get("importance", 0),
            })
    actions.sort(key=lambda item: (-as_int(item.get("importance")), as_float((item.get("box") or {}).get("y"))))
    return actions[:15]


def _build_tables_digest(payload: dict[str, Any]) -> dict[str, Any]:
    tables = payload.get("tables") or []
    data_tables = [table for table in tables if table.get("is_data")]
    items: list[dict[str, Any]] = []
    for table in data_tables[:10]:
        items.append({
            "caption": table.get("caption") or None,
            "kind": table.get("kind") or "data",
            "headers": (table.get("headers") or [])[:10],
            "rows": (table.get("rows") or [])[:3],
            "row_count": as_int(table.get("row_count")),
            "column_count": as_int(table.get("column_count")),
            "box": table.get("box"),
            "truncated": bool(table.get("truncated")),
        })
    return {
        "total": len(tables),
        "data": len(data_tables),
        "navboxes": sum(1 for table in tables if table.get("kind") == "nav"),
        "infoboxes": sum(1 for table in tables if table.get("kind") == "infobox"),
        "empty": sum(1 for table in tables if table.get("empty")),
        "items": items,
    }


def _build_media(payload: dict[str, Any]) -> dict[str, Any]:
    elements = payload.get("elements") or []
    images = [image for image in payload.get("images") or [] if clean_text(image.get("alt"))]
    images = images[:14]
    media = []
    for element in elements:
        if element.get("tag") in {"video", "audio", "iframe"} and _is_visible(element) and not element.get("is_overlay"):
            media.append({
                "tag": element.get("tag"),
                "label": clip(_label(element) or _text(element) or element.get("src"), 160),
                "box": element.get("box"),
            })
    decorative = sum(1 for image in payload.get("images") or [] if not clean_text(image.get("alt")))
    return {
        "images": images,
        "images_total": len(payload.get("images") or []),
        "decorative_images": decorative,
        "embedded": media[:8],
    }


def _build_layout(payload: dict[str, Any], overlays: list[dict[str, Any]]) -> dict[str, Any]:
    sections = payload.get("sections") or []
    elements = payload.get("elements") or []
    viewport = payload.get("viewport") or {}
    document = payload.get("document") or {}

    def first_section(kind: str) -> dict[str, Any] | None:
        return next((section for section in sections if section.get("kind") == kind), None)

    header = first_section("header")
    main = first_section("main")
    footer = first_section("footer")
    aside = first_section("aside")
    sidebars: list[dict[str, Any]] = []
    if aside:
        sidebars.append({
            "label": aside.get("label") or "Боковая колонка",
            "box": aside.get("box"),
            "source": "aside",
        })
    main_width = as_float((main or {}).get("box", {}).get("width"))
    main_x = as_float((main or {}).get("box", {}).get("x"))
    if main_width >= 500:
        for element in elements:
            box = element.get("box") or {}
            width = as_float(box.get("width"))
            height = as_float(box.get("height"))
            x = as_float(box.get("x"))
            if width < 100 or height < 100 or width > main_width * 0.25:
                continue
            if element.get("category") not in {"container", "table", "text", "landmark", "image"}:
                continue
            is_side = (x >= main_x + main_width * 0.55) or (x + width <= main_x + main_width * 0.45)
            if not is_side:
                continue
            sidebars.append({
                "label": clip(_label(element) or _text(element) or element.get("tag"), 120),
                "box": box,
                "source": "geometry",
            })
            if len(sidebars) >= 6:
                break
    columns = "одноколоночный"
    if sidebars:
        columns = "двухколоночный (основная область + боковая колонка)"

    fixed = []
    for element in elements:
        flags = element.get("flags") or []
        if "fixed" in flags or "sticky" in flags:
            fallback = {
                "header": "Шапка",
                "footer": "Подвал",
                "nav": "Меню",
                "dialog": "Диалоговое окно",
            }.get(clean_text(element.get("tag")).lower(), clean_text(element.get("tag")) or "элемент")
            fixed.append({
                "label": clip(_label(element) or _text(element) or fallback, 120),
                "position": "fixed" if "fixed" in flags else "sticky",
                "box": element.get("box"),
            })
    fixed.sort(key=lambda item: as_float((item.get("box") or {}).get("y")))
    viewport_height = as_float(viewport.get("height"))
    above_fold = sum(
        1 for element in elements
        if viewport_height and as_float((element.get("box") or {}).get("y")) < viewport_height
        and element.get("importance", 0) >= 30
    )
    screen_count = round(as_float(document.get("height")) / viewport_height, 1) if viewport_height else None
    return {
        "header": header,
        "main": main,
        "footer": footer,
        "aside": aside,
        "sidebars": sidebars[:6],
        "columns": columns,
        "fixed": fixed[:8],
        "overlays": overlays[:5],
        "above_fold_elements": above_fold,
        "screen_count": screen_count,
        "viewport": viewport,
        "document": document,
        "content_width": as_float((main or {}).get("box", {}).get("width")) if main else as_float(document.get("width")),
    }


def _build_removed(payload: dict[str, Any], noise: Counter[str], blocks: list[dict[str, Any]], navigation: dict[str, Any], overlays: list[dict[str, Any]]) -> dict[str, Any]:
    counts = payload.get("counts") or {}
    decorative = sum(1 for image in payload.get("images") or [] if not clean_text(image.get("alt")))
    return {
        "hidden": as_int(counts.get("hidden_skipped")),
        "filtered_dom": as_int(counts.get("filtered_out")),
        "duplicates": noise.get("duplicate", 0),
        "boilerplate": noise.get("boilerplate", 0) + noise.get("copyright", 0),
        "offscreen": noise.get("offscreen", 0),
        "overlay_text": noise.get("overlay", 0),
        "social_links": noise.get("social", 0),
        "cookie_overlays": len(overlays),
        "decorative_images": decorative,
        "navigation_links": navigation.get("nav_links_total", 0),
        "footer_links": navigation.get("footer_total", 0),
        "navboxes": sum(1 for table in payload.get("tables") or [] if table.get("kind") == "nav"),
        "secondary_sections": 0,
        "sections_omitted": max(0, len(blocks) - 12),
    }


def build_semantic(payload: dict[str, Any], max_chars: int = 18000) -> tuple[dict[str, Any], str]:
    elements = [element for element in payload.get("elements") or [] if _is_visible(element)]
    page = payload.get("page") or {}
    page_type = _guess_page_type(payload)
    summary = _build_summary(payload, page_type)

    source_seen: set[str] = set()
    source_text_chars = 0
    for element in elements:
        if element.get("category") in {"heading", "text"}:
            value = _text(element)
        elif element.get("category") in {"link", "button", "field"}:
            value = _label(element)
        else:
            continue
        key = value.casefold()
        if value and key not in source_seen:
            source_seen.add(key)
            source_text_chars += len(value)

    overlays: list[dict[str, Any]] = []
    for element in elements:
        if _is_cookie_overlay(element):
            overlays.append({
                "label": clip(_label(element) or "Запрос согласия", 140),
                "box": element.get("box"),
            })
    image_alts = {
        clean_text(image.get("alt")).casefold()
        for image in payload.get("images") or []
        if clean_text(image.get("alt"))
    }
    table_ids = {element.get("id") for element in elements if element.get("tag") == "table"}
    element_by_id = {element.get("id"): element for element in elements}
    table_descendants: set[str] = set()
    for element in elements:
        parent_id = element.get("parent_id")
        visited: set[str] = set()
        while parent_id and parent_id not in visited:
            visited.add(parent_id)
            if parent_id in table_ids:
                table_descendants.add(element.get("id"))
                break
            parent = element_by_id.get(parent_id)
            parent_id = parent.get("parent_id") if parent else None

    seen: set[tuple[str, str]] = set()
    content: list[dict[str, Any]] = []
    noise: Counter[str] = Counter()
    for element in elements:
        region = _region(element)
        category = element.get("category")
        if _is_above_document(element):
            noise["offscreen"] += 1
            continue
        if element.get("id") in table_descendants:
            noise["table_content"] += 1
            continue
        if element.get("is_overlay"):
            noise["overlay"] += 1
            continue
        if element.get("tag") == "figcaption" and _text(element).casefold() in image_alts:
            noise["duplicate"] += 1
            continue
        if region in {"nav", "footer"}:
            if category == "link":
                noise["navigation"] += 1
            continue
        if region == "header":
            # Header typically mixes navigation chrome with a hero. Keep the hero
            # headings/text, but do not pull logo, menu links or CTA buttons into content.
            if category in {"link", "button", "image"}:
                if category == "link":
                    noise["navigation"] += 1
                continue
        if region in {"dialog", "form"}:
            if category == "link":
                noise["navigation"] += 1
            continue
        if category not in {"heading", "text", "link", "button", "image"}:
            continue
        reason = _noise_reason(element, seen)
        if reason:
            noise[reason] += 1
            if reason == "overlay":
                continue
            continue
        content.append(element)

    content.sort(key=lambda element: as_int(element.get("order")))
    code_parents = {
        element.get("parent_id")
        for element in elements
        if element.get("tag") == "pre" and element.get("parent_id")
    }
    heading_levels = [as_int(heading.get("level"), 2) for heading in payload.get("headings") or []]
    section_level = 2 if any(level <= 2 for level in heading_levels) else 3
    blocks, omitted = _assign_blocks(content, section_level=section_level, code_parents=code_parents)
    navigation = _build_navigation(payload)
    tables = _build_tables_digest(payload)
    forms = _build_forms(payload)
    capabilities = _build_capabilities(payload, navigation, overlays)
    key_actions = _build_key_actions(payload)
    media = _build_media(payload)
    layout = _build_layout(payload, overlays)
    removed = _build_removed(payload, noise, blocks, navigation, overlays)
    removed["sections_omitted"] = omitted
    removed["secondary_sections"] = sum(
        1 for element in content
        if element.get("category") == "heading"
        and SECONDARY_SECTION_RE.match(_text(element))
    )

    for block in blocks:
        if block["heading"]:
            block["title"] = clip(_text(block["heading"]) or _label(block["heading"]), 180)
            block["heading_id"] = block["heading"].get("id")
        else:
            block["title"] = "Вводная часть" if block["summary_parts"] else "Основное содержание"
            block["heading_id"] = None
        block["heading_level"] = block["level"]
        block["summary"] = clip(block.get("summary"), 700)
        block["box"] = block.get("box") or (block["heading"].get("box") if block["heading"] else None)
        block["element_ids"] = _unique(
            element.get("id") for element in block.get("box_items") or [] if element.get("id")
        )[:400]
        block["element_count"] = len(block["element_ids"])
        block.pop("items", None)
        block.pop("box_items", None)
        block.pop("heading", None)
        block.pop("summary_parts", None)

    kept_ids: list[str] = []
    for block in blocks:
        kept_ids.extend(block.get("element_ids") or [])
        kept_ids.extend(item.get("id") for item in block.get("actions") or [] if item.get("id"))
        kept_ids.extend(item.get("id") for item in block.get("links") or [] if item.get("id"))
    kept_ids.extend(
        element["id"] for element in elements
        if element.get("category") in {"button", "field"} and _region(element) in {"main", "body", "article"}
    )

    content_chars = sum(len(block.get("summary") or "") + sum(len(point) for point in block.get("points") or []) for block in blocks)
    content_chars += sum(len(item.get("label") or "") for item in key_actions)
    content_chars += sum(len(item or "") for item in navigation.get("primary") or [])
    content_chars += sum(len(field.get("label") or "") for form in forms for field in form.get("fields") or [])
    content_chars += sum(
        len(table.get("caption") or "") + sum(len(cell) for row in table.get("rows") or [] for cell in row)
        for table in tables.get("items") or []
    )
    content_chars += sum(len(capability) for capability in capabilities)
    ratio = 0.0
    if source_text_chars > 0:
        ratio = round(max(0.0, 1.0 - min(1.0, content_chars / source_text_chars)), 4)

    digest: dict[str, Any] = {
        "file": "semantic.txt",
        "model": "heuristic-v1",
        "url": (payload.get("capture") or {}).get("final_url") or (payload.get("capture") or {}).get("requested_url") or "",
        "title": clean_text(page.get("title")),
        "page_type": page_type,
        "summary": summary,
        "language": clean_text(page.get("lang")),
        "sections": blocks,
        "navigation": navigation,
        "tables": tables,
        "forms": forms,
        "capabilities": capabilities,
        "key_actions": key_actions,
        "media": media,
        "layout": layout,
        "removed": removed,
        "completeness": {
            "scroll": payload.get("scroll") or {},
            "image_health": payload.get("image_health") or {},
            "tables_total": as_int((payload.get("counts") or {}).get("tables")),
            "tables_empty": as_int((payload.get("counts") or {}).get("empty_tables")),
        },
        "stats": {
            "source_text_chars": source_text_chars,
            "content_chars": content_chars,
            "compression_ratio": ratio,
            "source_elements": len(payload.get("elements") or []),
            "kept_elements": len(set(kept_ids)),
            "sections_total": len(blocks) + omitted,
            "sections_kept": len(blocks),
            "semantic_file_chars": 0,
        },
        "notes": [],
    }

    warnings = (payload.get("capture") or {}).get("warnings") or []
    status = as_int((payload.get("capture") or {}).get("http_status"))
    if status >= 400 and not any(f"HTTP {status}" in str(warning) for warning in warnings):
        digest["notes"].append(f"HTTP-статус страницы: {status}.")
    if (payload.get("counts") or {}).get("truncated"):
        digest["notes"].append("Список элементов ограничен настройкой max-elements.")
    for warning in warnings[:5]:
        digest["notes"].append(clip(warning, 300))
    if overlays:
        digest["notes"].append("На странице присутствует запрос согласия / модальное окно; его текст исключён из основного содержания.")

    text = _render_semantic(digest, max_chars=max_chars)
    digest["stats"]["semantic_file_chars"] = len(text)
    return digest, text


def _coord(box: Any) -> str:
    return format_box(box) if isinstance(box, dict) else ""


def _render_semantic(digest: dict[str, Any], max_chars: int = 18000) -> str:
    page_type = digest.get("page_type") or "страница"
    stats = digest.get("stats") or {}
    layout = digest.get("layout") or {}
    viewport = layout.get("viewport") or {}
    document = layout.get("document") or {}
    ratio = as_float(stats.get("compression_ratio")) * 100
    lines: list[str] = [
        "СМЫСЛОВОЙ СЛЕПОК СТРАНИЦЫ",
        "=" * 32,
        f"URL: {digest.get('url') or ''}",
        f"Заголовок: {digest.get('title') or ''}",
        f"Тип страницы: {page_type}",
    ]
    if digest.get("language"):
        lines.append(f"Язык: {digest['language']}")
    if viewport:
        lines.append(f"Viewport: {as_int(viewport.get('width'))}×{as_int(viewport.get('height'))} px")
    if document:
        lines.append(f"Размер документа: {as_int(document.get('width'))}×{as_int(document.get('height'))} px")
    lines.append(
        f"Сжатие: {ratio:.0f}% (уникального текста {format_number(stats.get('source_text_chars'))} → "
        f"смыслового ядра {format_number(stats.get('content_chars'))} символов)"
    )
    lines.extend(["", "КРАТКО", "-" * 32, digest.get("summary") or ""])

    lines.extend(["", "ОСНОВНЫЕ РАЗДЕЛЫ", "-" * 32])
    blocks = digest.get("sections") or []
    if not blocks:
        lines.append("Явно выраженные содержательные разделы не найдены.")
    current_chars = sum(len(line) + 1 for line in lines)
    omitted_by_limit = 0
    for index, block in enumerate(blocks, start=1):
        title = block.get("title") or "Без заголовка"
        level = block.get("heading_level") or 0
        marker = f"H{level}" if level else "блок"
        block_lines = [f"{index}. [{marker}] {title}"]
        if block.get("box"):
            block_lines[0] += f" @ {_coord(block['box'])}"
        if block.get("summary"):
            block_lines.append(f"   Текст: {block['summary']}")
        points = block.get("points") or []
        if points:
            block_lines.append("   Ключевые пункты:")
            for point in points:
                block_lines.append(f"   - {point}")
        actions = block.get("actions") or []
        if actions:
            rendered = ", ".join(
                f"«{action.get('label')}»{(' ' + _coord(action.get('box'))) if action.get('box') else ''}"
                for action in actions[:4]
            )
            block_lines.append(f"   Действия: {rendered}")
        links = block.get("links") or []
        if links:
            rendered = ", ".join(
                f"«{link.get('label')}»" + (f" → {link.get('href')}" if link.get("href") else "")
                for link in links[:3]
            )
            block_lines.append(f"   Ссылки: {rendered}")
        images = block.get("images") or []
        if images:
            rendered = "; ".join(f"«{image.get('alt')}»" for image in images[:3])
            block_lines.append(f"   Изображения: {rendered}")
        block_lines.append("")

        block_chars = sum(len(line) + 1 for line in block_lines)
        if index > 1 and current_chars + block_chars > max_chars - 3200:
            omitted_by_limit = len(blocks) - index + 1
            break
        lines.extend(block_lines)
        current_chars += block_chars

    if omitted_by_limit:
        lines.append(f"[Ещё {omitted_by_limit} раздел(ов) опущено, чтобы сохранить лимит semantic.txt.]")
        digest.setdefault("notes", []).append(
            f"Из-за лимита символов опущено разделов: {omitted_by_limit}."
        )
        digest.setdefault("removed", {})["sections_omitted"] = (
            as_int((digest.get("removed") or {}).get("sections_omitted")) + omitted_by_limit
        )
        digest.setdefault("stats", {})["sections_kept"] = max(1, len(blocks) - omitted_by_limit)

    navigation = digest.get("navigation") or {}
    nav_groups = navigation.get("groups") or []
    lines.extend(["НАВИГАЦИЯ", "-" * 32])
    if nav_groups:
        for group in nav_groups:
            items = [item.get("text") for item in group.get("items") or []]
            total = as_int(group.get("total"))
            shown = " · ".join(items[:24])
            if total > len(items[:24]):
                shown += f" · … ещё {total - len(items[:24])}"
            lines.append(f"{group.get('label') or 'Меню'} ({total}): {shown}")
    else:
        lines.append("Отдельное меню не обнаружено.")
    footer = navigation.get("footer") or []
    if footer:
        lines.append("Подвал: " + " · ".join(item.get("text") or "" for item in footer[:12]))
    lines.append("")

    table_info = digest.get("tables") or {}
    if as_int(table_info.get("total")):
        lines.extend(["ТАБЛИЦЫ", "-" * 32])
        lines.append(
            f"Всего таблиц: {table_info.get('total')} | данных: {table_info.get('data')} "
            f"| infobox: {table_info.get('infoboxes')} | navbox: {table_info.get('navboxes')}"
        )
        for index, table in enumerate(table_info.get("items") or [], start=1):
            caption = table.get("caption") or "без caption"
            line = (
                f"{index}. [{table.get('kind')}] «{caption}»"
                f" — {table.get('row_count')}×{table.get('column_count')}"
            )
            if table.get("box"):
                line += f" @ {_coord(table['box'])}"
            lines.append(line)
            if table.get("headers"):
                lines.append("   Заголовки: " + " | ".join(table["headers"][:10]))
            for row in (table.get("rows") or [])[:2]:
                if any(row):
                    lines.append("   | " + " | ".join(clip(cell, 160) for cell in row[:10]))
        if as_int(table_info.get("data")) > len(table_info.get("items") or []):
            lines.append(f"… ещё таблиц: {as_int(table_info.get('data')) - len(table_info.get('items') or [])}")
        lines.append("")

    forms = digest.get("forms") or []
    lines.extend(["ФОРМЫ И ФУНКЦИИ", "-" * 32])
    if forms:
        for index, form in enumerate(forms, start=1):
            lines.append(f"{index}. {form.get('label') or 'Форма'} ({form.get('method') or 'GET'}"
                         + (f" {form.get('action')}" if form.get("action") else "") + ")")
            field_parts = []
            for field in form.get("fields") or []:
                part = field.get("label") or field.get("type") or "поле"
                part += f" [{field.get('type')}]"
                if field.get("required"):
                    part += " *"
                if field.get("placeholder"):
                    part += f" ({field['placeholder']})"
                if field.get("options"):
                    part += f", вариантов: {field['options']}"
                field_parts.append(part)
            if field_parts:
                lines.append("   Поля: " + "; ".join(field_parts))
            buttons = [button.get("label") for button in form.get("buttons") or [] if button.get("label")]
            if buttons:
                lines.append("   Кнопки: " + ", ".join(buttons))
    else:
        lines.append("Формы не обнаружены.")

    capabilities = digest.get("capabilities") or []
    if capabilities:
        lines.extend(["", "ВОЗМОЖНОСТИ", "-" * 32])
        for capability in capabilities:
            lines.append(f"- {capability}")

    actions = digest.get("key_actions") or []
    if actions:
        lines.extend(["", "КЛЮЧЕВЫЕ ДЕЙСТВИЯ", "-" * 32])
        for action in actions:
            coord = f" @ {_coord(action.get('box'))}" if action.get("box") else ""
            lines.append(f"- [{action.get('kind')}] «{action.get('label')}»{coord}")

    media = digest.get("media") or {}
    if media.get("images") or media.get("embedded"):
        lines.extend(["", "ИЗОБРАЖЕНИЯ И МЕДИА", "-" * 32])
        for image in (media.get("images") or [])[:10]:
            coord = f" @ {_coord(image.get('box'))}" if image.get("box") else ""
            lines.append(f"- {image.get('alt')}{coord}")
        for item in (media.get("embedded") or [])[:5]:
            lines.append(f"- [{item.get('tag')}] {item.get('label') or 'без подписи'}")
        if as_int(media.get("images_total")) > len(media.get("images") or []):
            lines.append(
                f"- Всего изображений: {media.get('images_total')}, "
                f"декоративных без alt: {media.get('decorative_images')}"
            )

    lines.extend(["", "МАКЕТ", "-" * 32])
    for key, label in (("header", "Шапка"), ("main", "Основная область"), ("aside", "Боковая колонка"), ("footer", "Подвал")):
        section = layout.get(key)
        if section:
            lines.append(f"- {label}: «{section.get('label')}» @ {_coord(section.get('box'))}")
    lines.append(f"- Колонки: {layout.get('columns')}")
    if layout.get("sidebars"):
        rendered = "; ".join(
            f"«{item.get('label')}» @ {_coord(item.get('box'))}" for item in layout["sidebars"][:4]
        )
        lines.append(f"- Боковые блоки: {rendered}")
    if layout.get("fixed"):
        fixed = ", ".join(
            f"«{item.get('label')}» ({item.get('position')})" for item in layout["fixed"][:5]
        )
        lines.append(f"- Фиксированные/липкие элементы: {fixed}")
    if layout.get("above_fold_elements"):
        lines.append(f"- Значимых элементов в первом экране: {layout['above_fold_elements']}")
    if layout.get("screen_count"):
        lines.append(f"- Высота страницы: около {layout['screen_count']} экранов")

    completeness = digest.get("completeness") or {}
    scroll = completeness.get("scroll") or {}
    health = completeness.get("image_health") or {}
    lines.extend(["", "ПОЛНОТА", "-" * 32])
    if scroll:
        lines.append(
            f"- Автоскролл: {as_int(scroll.get('screens_scrolled'))} из "
            f"{as_int(scroll.get('screens_total'))} экранов; "
            f"полное покрытие: {'да' if scroll.get('complete') else 'нет'}"
        )
    if health:
        lines.append(
            f"- Изображения: загружено {as_int(health.get('loaded'))} из "
            f"{as_int(health.get('meaningful'))} не-декоративных"
        )
    if completeness.get("tables_total"):
        lines.append(
            f"- Таблицы: {as_int(completeness.get('tables_total'))}, "
            f"без содержимого: {as_int(completeness.get('tables_empty'))}"
        )

    removed = digest.get("removed") or {}
    lines.extend(["", "СЖАТИЕ", "-" * 32])
    lines.append(
        "Удалено/сокращено: дубликаты — {duplicates}, шаблонные фразы — {boilerplate}, "
        "скрытые элементы — {hidden}, декоративные изображения — {decorative}, "
        "навигационных ссылок — {navigation}, ссылок подвала — {footer}, "
        "navbox-таблиц — {navboxes}, второстепенных разделов — {secondary}.".format(            duplicates=as_int(removed.get("duplicates")),
            boilerplate=as_int(removed.get("boilerplate")),
            hidden=as_int(removed.get("hidden")),
            decorative=as_int(removed.get("decorative_images")),
            navigation=as_int(removed.get("navigation_links")),
            footer=as_int(removed.get("footer_links")),
            navboxes=as_int(removed.get("navboxes")),
            secondary=as_int(removed.get("secondary_sections")),
        )
    )
    if removed.get("sections_omitted"):
        lines.append(f"Второстепенных разделов не включено: {removed['sections_omitted']}.")

    notes = digest.get("notes") or []
    if notes:
        lines.extend(["", "ПРИМЕЧАНИЯ", "-" * 32])
        for note in notes:
            lines.append(f"- {note}")

    text = "\n".join(lines).strip() + "\n"
    if len(text) > max_chars:
        text = text[: max(0, max_chars - 80)].rsplit("\n", 1)[0].rstrip()
        text += "\n\n[Описание сокращено до заданного лимита.]\n"
    return text
