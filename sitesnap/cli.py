from __future__ import annotations

import argparse
import sys
import traceback
from pathlib import Path
from urllib.parse import urlparse

from .analyzer import build_payload, parse_static_html
from .capture import CaptureOptions, SnapshotError, capture_page
from .reports import write_outputs
from .utils import (
    VERSION,
    format_number,
    host_slug,
    safe_name,
    timestamp_for_folder,
    unique_output_dir,
)


def _parse_viewport(value: str) -> tuple[int, int]:
    match = value.lower().replace("×", "x").split("x")
    if len(match) != 2:
        raise argparse.ArgumentTypeError("Ожидается формат ШИРИНАxВЫСОТА, например 1440x900")
    try:
        width, height = (int(part) for part in match)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Ширина и высота должны быть целыми числами") from exc
    if not (320 <= width <= 3840 and 240 <= height <= 2160):
        raise argparse.ArgumentTypeError("Допустимый viewport: 320–3840 × 240–2160")
    return width, height


def _normalize_url(value: str) -> str:
    text = (value or "").strip()
    if not text:
        raise SnapshotError("URL не указан.")
    if "://" not in text:
        text = "https://" + text
    parsed = urlparse(text)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise SnapshotError("Поддерживаются только http:// и https:// URL.")
    if not parsed.netloc:
        raise SnapshotError("В URL отсутствует домен.")
    return text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sitesnap",
        description=(
            "Создаёт цифровой слепок веб-страницы: HTML, геометрию элементов, "
            "структуру и сжатое смысловое описание для нейросети."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Примеры:\n"
            "  python site_snapshot.py https://example.com\n"
            "  python site_snapshot.py example.com --output-root snapshots --wait-ms 3000\n"
            "  python site_snapshot.py https://site.ru --viewport 1920x1080 --headful\n"
        ),
    )
    parser.add_argument("url", nargs="?", help="URL страницы (http/https)")
    parser.add_argument("-o", "--output-root", default="snapshots", help="Корневая папка результатов (по умолчанию: snapshots)")
    parser.add_argument("--name", help="Имя папки результата (по умолчанию: домен_дата_время)")
    parser.add_argument("--browser", choices=("auto", "chromium", "chrome", "msedge"), default="auto", help="Браузер Playwright (по умолчанию: auto)")
    parser.add_argument("--viewport", type=_parse_viewport, default=(1440, 900), metavar="WxH", help="Размер viewport, например 1440x900")
    parser.add_argument("--timeout", type=int, default=30000, metavar="MS", help="Таймаут навигации в миллисекундах (по умолчанию: 30000)")
    parser.add_argument("--wait-ms", type=int, default=1500, metavar="MS", help="Дополнительное ожидание динамики после загрузки (по умолчанию: 1500)")
    parser.add_argument("--wait-for", metavar="CSS", help="Дождаться появления CSS-селектора перед снимком")
    parser.add_argument("--no-scroll", action="store_true", help="Не прокручивать страницу для lazy-load")
    parser.add_argument("--max-scroll-screens", type=int, default=0, metavar="N", help="Максимум экранов автоскролла; 0 = вся страница")
    parser.add_argument("--scroll-pause", type=int, default=250, metavar="MS", help="Пауза между шагами автоскролла (по умолчанию: 250)")
    parser.add_argument("--scroll-time-limit", type=int, default=30000, metavar="MS", help="Лимит времени автоскролла (по умолчанию: 30000)")
    parser.add_argument("--max-elements", type=int, default=5000, metavar="N", help="Максимум извлекаемых элементов (по умолчанию: 5000)")
    parser.add_argument("--semantic-limit", type=int, default=18000, metavar="N", help="Лимит символов semantic.txt (по умолчанию: 18000)")
    parser.add_argument("--user-agent", help="Переопределить User-Agent браузера")
    parser.add_argument("--ignore-https-errors", action="store_true", help="Игнорировать ошибки HTTPS-сертификата")
    parser.add_argument("--headful", action="store_true", help="Показать окно браузера")
    parser.add_argument("--quiet", action="store_true", help="Не печатать прогресс")
    parser.add_argument("--traceback", action="store_true", help="Печатать полный traceback при ошибке")
    parser.add_argument("--version", action="version", version=f"SiteSnap {VERSION}")
    return parser


def _progress(quiet: bool, message: str) -> None:
    if not quiet:
        print(message, flush=True)


def _configure_stdio() -> None:
    """Keep Russian paths/messages readable in Windows terminals and redirected pipes."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass


def _print_summary(output_dir: Path, payload: dict, paths: dict[str, Path]) -> None:
    counts = payload.get("counts") or {}
    semantic = payload.get("semantic") or {}
    stats = semantic.get("stats") or {}
    ratio = float(stats.get("compression_ratio") or 0) * 100
    print("")
    print("Готово.")
    print(f"  Страница: {payload.get('page', {}).get('title') or '—'}")
    print(f"  Папка:    {output_dir}")
    print(
        f"  Элементов: {format_number(counts.get('elements'))} | "
        f"заголовков: {format_number(counts.get('headings'))} | "
        f"ссылок: {format_number(counts.get('links'))} | "
        f"форм: {format_number(counts.get('forms'))} | "
        f"изображений: {format_number(counts.get('images'))}"
    )
    print(f"  Сжатие:   {ratio:.0f}% (semantic.txt: {format_number(stats.get('semantic_file_chars'))} символов)")
    print("  Файлы:")
    for name in ("page.html", "structure.txt", "semantic.txt", "structure.json"):
        print(f"    {paths[name]}")


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.url:
        parser.error("Укажите URL страницы или используйте --help.")
    if args.max_elements < 1:
        parser.error("--max-elements должен быть не меньше 1.")
    if args.semantic_limit < 500:
        parser.error("--semantic-limit должен быть не меньше 500.")

    try:
        url = _normalize_url(args.url)
    except SnapshotError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 2

    _progress(args.quiet, f"Загрузка: {url}")
    _progress(
        args.quiet,
        f"  браузер={args.browser}, viewport={args.viewport[0]}x{args.viewport[1]}, "
        f"ожидание={args.wait_ms} мс, автоскролл={'да' if not args.no_scroll else 'нет'}",
    )

    options = CaptureOptions(
        url=url,
        timeout_ms=max(3000, args.timeout),
        wait_ms=max(0, args.wait_ms),
        viewport_width=args.viewport[0],
        viewport_height=args.viewport[1],
        browser=args.browser,
        headless=not args.headful,
        user_agent=args.user_agent,
        ignore_https_errors=args.ignore_https_errors,
        scroll=not args.no_scroll,
        max_scroll_screens=max(0, args.max_scroll_screens),
        scroll_pause_ms=max(50, args.scroll_pause),
        scroll_time_limit_ms=max(1000, args.scroll_time_limit),
        max_elements=args.max_elements,
        wait_for=args.wait_for,
    )

    try:
        capture = capture_page(options)
    except SnapshotError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        if args.traceback:
            traceback.print_exc()
        return 2
    except KeyboardInterrupt:
        print("\nПрервано пользователем.", file=sys.stderr)
        return 130

    _progress(args.quiet, f"  HTML получен: {format_number(len(capture['html'].encode('utf-8')))} байт")
    if capture.get("warnings"):
        for warning in capture["warnings"]:
            _progress(args.quiet, f"  ! {warning}")

    _progress(args.quiet, "Анализ DOM и геометрии...")
    try:
        static = parse_static_html(capture["html"], capture["final_url"])
        payload, semantic_text = build_payload(
            requested_url=url,
            capture=capture,
            static=static,
            semantic_limit=args.semantic_limit,
        )
    except Exception as exc:
        print(f"Ошибка анализа: {exc}", file=sys.stderr)
        if args.traceback:
            traceback.print_exc()
        return 2

    output_root = Path(args.output_root).expanduser()
    base_name = safe_name(args.name) if args.name else f"{host_slug(capture.get('final_url') or url)}_{timestamp_for_folder()}"
    try:
        output_dir = unique_output_dir(output_root, base_name)
        _progress(args.quiet, f"Сохранение: {output_dir}")
        paths = write_outputs(
            output_dir,
            html=capture["html"],
            payload=payload,
            semantic_text=semantic_text,
        )
    except OSError as exc:
        print(f"Ошибка сохранения результатов: {exc}", file=sys.stderr)
        if args.traceback:
            traceback.print_exc()
        return 2
    except Exception as exc:
        print(f"Ошибка формирования отчётов: {exc}", file=sys.stderr)
        if args.traceback:
            traceback.print_exc()
        return 2

    _print_summary(output_dir, payload, paths)
    return 0
