from __future__ import annotations

from pathlib import Path
from typing import Any

from .utils import (
    as_float,
    as_int,
    atomic_write_json,
    atomic_write_text,
    clip,
    format_box,
    format_number,
)


def _ordered_children(elements: list[dict[str, Any]]) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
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
        values.sort(key=lambda item: as_int(item.get("order")))
    roots.sort(key=lambda item: as_int(item.get("order")))
    return children, roots


def _browser_label(capture: dict[str, Any]) -> str:
    browser = capture.get("browser") or {}
    if isinstance(browser, dict):
        name = browser.get("channel") or browser.get("name") or "chromium"
        version = browser.get("version") or ""
        return f"{name} {version}".strip()
    return str(browser)


def _status_label(payload: dict[str, Any]) -> str:
    capture = payload.get("capture") or {}
    status = capture.get("http_status")
    if status is None:
        return "не определён"
    if status >= 400:
        return f"{status} (страница могла быть ошибкой)"
    return str(status)


def _section_line(section: dict[str, Any]) -> str:
    return (
        f"- [{section.get('kind')}] «{section.get('label')}» @ {format_box(section.get('box'))}"
        f" | элементов: {as_int(section.get('element_count'))}"
        f" | текста: {format_number(section.get('text_chars'))} симв."
    )


def _element_attrs(element: dict[str, Any]) -> str:
    parts: list[str] = []
    if element.get("href"):
        parts.append(f"href={element['href']}")
    if element.get("src"):
        parts.append(f"src={element['src']}")
    if element.get("action"):
        parts.append(f"action={element['action']}")
    if element.get("method"):
        parts.append(f"method={element['method']}")
    if element.get("type"):
        parts.append(f"type={element['type']}")
    if element.get("name"):
        parts.append(f"name={element['name']}")
    if element.get("placeholder"):
        parts.append(f"placeholder={element['placeholder']!r}")
    if element.get("alt"):
        parts.append(f"alt={element['alt']!r}")
    if element.get("title"):
        parts.append(f"title={element['title']!r}")
    if element.get("aria_label"):
        parts.append(f"aria-label={element['aria_label']!r}")
    if element.get("role"):
        parts.append(f"role={element['role']}")
    return "; ".join(parts)


def _element_line(element: dict[str, Any]) -> str:
    tag = element.get("tag") or "?"
    label = clip(element.get("label") or element.get("text"), 180)
    flags: list[str] = []
    if element.get("is_landmark"):
        flags.append("landmark")
    if element.get("interactive"):
        flags.append("interactive")
    if element.get("category") == "field":
        flags.append("field")
    for flag in element.get("flags") or []:
        if flag not in flags:
            flags.append(flag)
    flag_text = f" [{' '.join(flags)}]" if flags else ""
    style = element.get("style") or {}
    font = ""
    if style.get("fontSize"):
        font = f" font={style.get('fontSize')}/{style.get('fontWeight') or '?'}"
    position = style.get("position") or "static"
    label_text = f" «{label}»" if label else ""
    line = (
        f"- {element.get('id')} <{tag}>{flag_text}{label_text} @ {format_box(element.get('box'))}"
        f" | region={element.get('region') or 'body'} | pos={position}{font}"
        f" | важность={as_int(element.get('importance'))}"
    )
    text = element.get("text") or ""
    if text and (len(text) > 180 or text != label):
        line += f"\n    текст: {clip(text, 1200)}"
    attrs = _element_attrs(element)
    if attrs:
        line += f"\n    атрибуты: {attrs}"
    return line


def _render_tree(elements: list[dict[str, Any]]) -> list[str]:
    children, roots = _ordered_children(elements)
    lines: list[str] = []
    visited: set[str] = set()
    stack: list[tuple[dict[str, Any], int]] = [(element, 0) for element in reversed(roots)]
    while stack:
        element, depth = stack.pop()
        element_id = element.get("id")
        if element_id in visited:
            continue
        visited.add(element_id)
        indent = "  " * depth
        rendered = _element_line(element).splitlines()
        if rendered:
            lines.append(indent + rendered[0])
            for extra in rendered[1:]:
                lines.append(indent + "  " + extra.lstrip())
        for child in reversed(children.get(element_id, [])):
            stack.append((child, depth + 1))

    remaining = [element for element in elements if element.get("id") not in visited]
    if remaining:
        lines.append("")
        lines.append("ЭЛЕМЕНТЫ ВНЕ ОСНОВНОГО ДЕРЕВА")
        for element in remaining:
            lines.append(_element_line(element))
    return lines


def _render_forms(payload: dict[str, Any]) -> list[str]:
    forms = payload.get("forms") or []
    standalone = payload.get("standalone_fields") or []
    lines = ["ФОРМЫ", "-" * 64]
    if not forms and not standalone:
        lines.append("Формы и поля не обнаружены.")
        return lines
    for index, form in enumerate(forms, start=1):
        lines.append(f"{index}. «{form.get('label')}» @ {format_box(form.get('box'))}")
        lines.append(
            f"   action={form.get('action') or '—'} | method={form.get('method') or 'GET'}"
            f" | полей: {as_int(form.get('field_count'))}"
            + (" | есть пароль" if form.get("has_password") else "")
        )
        for field in form.get("fields") or []:
            required = " *" if field.get("required") else ""
            options = f", вариантов: {len(field.get('options') or [])}" if field.get("options") else ""
            lines.append(
                f"   - «{field.get('label') or field.get('name') or 'поле'}»"
                f" [{field.get('type')}]{required}{options} @ {format_box(field.get('box'))}"
            )
        if form.get("buttons"):
            lines.append("   кнопки: " + ", ".join(
                f"«{button.get('label')}»" for button in form["buttons"] if button.get("label")
            ))
    if standalone:
        lines.append("")
        lines.append("Поля вне формы:")
        for field in standalone:
            lines.append(
                f"- «{field.get('label') or field.get('name') or 'поле'}»"
                f" [{field.get('type')}] @ {format_box(field.get('box'))}"
            )
    return lines


def _render_tables(payload: dict[str, Any]) -> list[str]:
    tables = payload.get("tables") or []
    lines = ["ТАБЛИЦЫ", "-" * 64]
    if not tables:
        lines.append("Таблицы не обнаружены.")
        return lines
    for table in tables:
        kind = table.get("kind") or "data"
        caption = table.get("caption") or "без caption"
        lines.append(
            f"{table.get('index')}. [{kind}] «{clip(caption, 240)}» @ {format_box(table.get('box'))}"
            f" | строк: {as_int(table.get('row_count'))}"
            f" | столбцов: {as_int(table.get('column_count'))}"
            + (" | merged cells" if table.get("colspan_rowspan") else "")
            + (" | не видна" if not table.get("visible") else "")
        )
        if table.get("headers"):
            lines.append("   заголовки: " + " | ".join(clip(value, 120) for value in table["headers"][:12]))
        row_limit = 1 if kind == "nav" else 4
        for row in (table.get("rows") or [])[:row_limit]:
            lines.append("   | " + " | ".join(clip(value, 160) for value in row[:12]))
        if table.get("truncated"):
            lines.append("   … показаны первые строки; полные данные — в structure.json")
        if table.get("empty"):
            lines.append("   (содержимое не извлечено)")
    return lines


def _render_links(payload: dict[str, Any]) -> list[str]:
    links = payload.get("links") or []
    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for link in links:
        text = str(link.get("text") or "")
        href = str(link.get("href") or "")
        key = (text, href.split("#", 1)[0])
        if key in seen or (not text and not href):
            continue
        seen.add(key)
        unique.append(link)
    lines = ["ССЫЛКИ (УНИКАЛЬНЫЕ)", "-" * 64]
    if not unique:
        lines.append("Ссылки не обнаружены.")
    for link in unique[:700]:
        external = " [внешняя]" if link.get("external") else ""
        lines.append(
            f"- «{clip(link.get('text') or '—', 180)}»{external} @ {format_box(link.get('box'))}"
            f" → {link.get('href') or '—'}"
        )
    if len(unique) > 700:
        lines.append(f"… ещё {len(unique) - 700} уникальных ссылок (полный список — в structure.json).")
    return lines


def _render_images(payload: dict[str, Any]) -> list[str]:
    images = payload.get("images") or []
    lines = ["ИЗОБРАЖЕНИЯ", "-" * 64]
    if not images:
        lines.append("Изображения не обнаружены.")
    for image in images[:400]:
        alt = image.get("alt") or "—"
        lines.append(
            f"- «{clip(alt, 200)}» @ {format_box(image.get('box'))}"
            f" | {image.get('natural_width') or '?'}×{image.get('natural_height') or '?'}"
            f" | {image.get('src') or 'нет src'}"
        )
    if len(images) > 400:
        lines.append(f"… ещё {len(images) - 400} изображений (полный список — в structure.json).")
    return lines


def _render_resources(payload: dict[str, Any]) -> list[str]:
    resources = payload.get("resources") or {}
    styles = resources.get("stylesheets") or {}
    scripts = resources.get("scripts") or {}
    summary = resources.get("summary") or {}
    lines = ["РЕСУРСЫ", "-" * 64]
    lines.append(
        f"CSS: статических ссылок {len(styles.get('static_urls') or [])}, "
        f"runtime-таблиц {len(styles.get('runtime') or [])}, "
        f"inline {format_number(styles.get('inline_bytes'))} байт"
    )
    for url in (styles.get("static_urls") or [])[:20]:
        lines.append(f"- CSS: {url}")
    lines.append(
        f"JS: статических ссылок {len(scripts.get('static_urls') or [])}, "
        f"runtime-скриптов {len(scripts.get('runtime') or [])}, "
        f"inline {format_number(scripts.get('inline_bytes'))} байт"
    )
    for url in (scripts.get("static_urls") or [])[:20]:
        lines.append(f"- JS: {url}")
    if summary:
        lines.append(
            f"Сеть: ответов {as_int(summary.get('total_responses'))}, "
            f"ошибок {as_int(summary.get('failed_total'))}, "
            f"по типам: {summary.get('by_type') or {}}"
        )
    return lines


def render_structure_txt(payload: dict[str, Any]) -> str:
    capture = payload.get("capture") or {}
    page = payload.get("page") or {}
    counts = payload.get("counts") or {}
    viewport = payload.get("viewport") or {}
    document = payload.get("document") or {}
    sections = payload.get("sections") or []
    lines: list[str] = [
        "ЦИФРОВОЙ СЛЕПОК СТРАНИЦЫ",
        "=" * 72,
        f"URL: {capture.get('requested_url') or ''}",
        f"Финальный URL: {capture.get('final_url') or ''}",
        f"Заголовок: {page.get('title') or ''}",
        f"Тип страницы: {(payload.get('semantic') or {}).get('page_type') or '—'}",
        f"Язык: {page.get('lang') or '—'}",
        f"HTTP: {_status_label(payload)}",
        f"Снимок: {capture.get('captured_at') or '—'}",
        f"Браузер: {_browser_label(capture)}",
        f"Viewport: {as_int(viewport.get('width'))}×{as_int(viewport.get('height'))} px",
        f"Документ: {as_int(document.get('width'))}×{as_int(document.get('height'))} px",
        f"Элементов извлечено: {format_number(counts.get('elements'))} "
        f"(DOM просмотрено: {format_number(counts.get('dom_nodes_scanned'))}, "
        f"скрыто: {format_number(counts.get('hidden_skipped'))})",
        f"Заголовков: {format_number(counts.get('headings'))} | "
        f"ссылок: {format_number(counts.get('links'))} | "
        f"кнопок: {format_number(counts.get('buttons'))} | "
        f"полей: {format_number(counts.get('fields'))} | "
        f"форм: {format_number(counts.get('forms'))} | "
        f"изображений: {format_number(counts.get('images'))} | "
        f"таблиц: {format_number(counts.get('tables'))}",
    ]
    scroll = payload.get("scroll") or {}
    if scroll:
        lines.append(
            f"Автоскролл: {as_int(scroll.get('screens_scrolled'))} из "
            f"{as_int(scroll.get('screens_total'))} экранов; "
            f"полное покрытие: {'да' if scroll.get('complete') else 'нет'}"
        )
    health = payload.get("image_health") or {}
    if health:
        lines.append(
            f"Изображения: загружено {as_int(health.get('loaded'))} из "
            f"{as_int(health.get('meaningful'))} не-декоративных"
        )
    if page.get("description"):
        lines.append(f"Описание: {page['description']}")
    if capture.get("warnings"):
        lines.append("Предупреждения: " + "; ".join(str(item) for item in capture["warnings"][:8]))

    lines.extend(["", "РАЗДЕЛЫ", "-" * 64])
    if sections:
        for section in sections:
            lines.append(_section_line(section))
    else:
        lines.append("Landmark-разделы не обнаружены.")

    lines.extend(["", "ДЕРЕВО ЭЛЕМЕНТОВ", "-" * 64])
    lines.extend(_render_tree(payload.get("elements") or []))
    lines.append("")

    lines.extend(_render_forms(payload))
    lines.append("")
    lines.extend(_render_tables(payload))
    lines.append("")
    lines.extend(_render_links(payload))
    lines.append("")
    lines.extend(_render_images(payload))
    lines.append("")
    lines.extend(_render_resources(payload))

    structured = payload.get("structured_data") or []
    if structured:
        lines.extend(["", "СТРУКТУРИРОВАННЫЕ ДАННЫЕ (JSON-LD)", "-" * 64])
        for item in structured:
            lines.append(
                f"- [{item.get('type') or '—'}] {item.get('name') or '—'}"
                + (f" — {clip(item.get('description'), 300)}" if item.get("description") else "")
            )

    lines.extend(["", "ФАЙЛЫ", "-" * 64])
    lines.append("- page.html — отрендеренный HTML-снимок.")
    lines.append("- structure.json — полные структурированные данные, включая все элементы и координаты.")
    lines.append("- semantic.txt — сжатое описание для нейросети.")
    lines.append("- structure.txt — этот человекочитаемый отчёт.")
    return "\n".join(lines).rstrip() + "\n"


def write_outputs(
    output_dir: Path,
    *,
    html: str,
    payload: dict[str, Any],
    semantic_text: str,
) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "page.html": output_dir / "page.html",
        "structure.txt": output_dir / "structure.txt",
        "semantic.txt": output_dir / "semantic.txt",
        "structure.json": output_dir / "structure.json",
    }
    atomic_write_text(paths["page.html"], html)
    atomic_write_text(paths["semantic.txt"], semantic_text)
    structure_text = render_structure_txt(payload)
    atomic_write_text(paths["structure.txt"], structure_text)
    atomic_write_json(paths["structure.json"], payload)
    return paths
