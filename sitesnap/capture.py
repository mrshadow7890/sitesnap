from __future__ import annotations

import os
import shutil
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .utils import as_int, clean_text, now_iso

EXTRACTOR_PATH = Path(__file__).with_name("extractor.js")


def _ensure_writable_temp() -> Path | None:
    """Use an isolated workspace-local temp root; sandboxes may deny the system temp."""
    configured = os.environ.get("SITESNAP_TEMP_DIR")
    candidates = [Path(configured)] if configured else []
    candidates.append(Path.cwd() / ".sitesnap-tmp")
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            session = Path(tempfile.mkdtemp(prefix="run-", dir=str(candidate)))
        except OSError:
            continue
        os.environ["TMP"] = str(session)
        os.environ["TEMP"] = str(session)
        os.environ["TMPDIR"] = str(session)
        tempfile.tempdir = str(session)
        return session
    return None


class SnapshotError(RuntimeError):
    pass


@dataclass
class CaptureOptions:
    url: str
    timeout_ms: int = 30000
    wait_ms: int = 1500
    viewport_width: int = 1440
    viewport_height: int = 900
    browser: str = "auto"
    headless: bool = True
    user_agent: str | None = None
    ignore_https_errors: bool = False
    scroll: bool = True
    max_scroll_screens: int = 12
    scroll_pause_ms: int = 250
    max_elements: int = 5000
    wait_for: str | None = None
    text_limit: int = 3000

    def public(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("url", None)
        data.pop("user_agent", None)
        data["viewport"] = f"{self.viewport_width}x{self.viewport_height}"
        return data


@dataclass
class NetworkCapture:
    responses: list[dict[str, Any]] = field(default_factory=list)
    failed: list[dict[str, Any]] = field(default_factory=list)
    truncated: bool = False


def _launch_browser(playwright: Any, kind: str, headless: bool, timeout_ms: int) -> tuple[Any, str]:
    candidates: list[str | None]
    if kind == "auto":
        candidates = [None, "msedge", "chrome"]
    elif kind == "chromium":
        candidates = [None]
    elif kind == "msedge":
        candidates = ["msedge"]
    elif kind == "chrome":
        candidates = ["chrome"]
    else:
        raise SnapshotError(f"Неизвестный браузер: {kind}")

    errors: list[str] = []
    for channel in candidates:
        label = channel or "chromium"
        kwargs: dict[str, Any] = {
            "headless": headless,
            "timeout": timeout_ms,
        }
        if channel:
            kwargs["channel"] = channel
        try:
            browser = playwright.chromium.launch(**kwargs)
            return browser, label
        except Exception as exc:  # Playwright raises different subclasses by platform
            message = clean_text(str(exc))
            errors.append(f"{label}: {message[:500]}")

    details = "\n".join(f"  - {item}" for item in errors)
    raise SnapshotError(
        "Не удалось запустить браузер Playwright.\n"
        "Установите Chromium командой:\n"
        "  .\\.venv\\Scripts\\python.exe -m playwright install chromium\n"
        "Либо установите Microsoft Edge / Google Chrome — режим --browser auto попробует их.\n"
        f"Технические детали:\n{details}"
    )


def _auto_scroll(page: Any, options: CaptureOptions) -> tuple[bool, list[str]]:
    warnings: list[str] = []
    if not options.scroll:
        return False, warnings

    viewport_height = as_int(page.evaluate("window.innerHeight"), options.viewport_height)
    if viewport_height <= 0:
        return False, ["Не удалось определить высоту viewport для автоскролла."]
    reached_end = False
    for screen in range(max(1, options.max_scroll_screens)):
        target = int(viewport_height * 0.85 * (screen + 1))
        page.evaluate("(y) => window.scrollTo(0, y)", target)
        page.wait_for_timeout(max(50, options.scroll_pause_ms))
        current_height = as_int(page.evaluate(
            "Math.max(document.documentElement.scrollHeight, document.body ? document.body.scrollHeight : 0)"
        ))
        if target >= current_height - viewport_height:
            reached_end = True
            break
    if not reached_end:
        warnings.append(
            f"Автоскролл остановлен на {options.max_scroll_screens} экранах; "
            "часть контента ниже могла не загрузиться."
        )
    page.evaluate("window.scrollTo(0, 0)")
    page.wait_for_timeout(300)
    return True, warnings


def _attach_network_listeners(page: Any) -> tuple[NetworkCapture, dict[str, Any]]:
    capture = NetworkCapture()
    console_errors: list[str] = []
    page_errors: list[str] = []
    dialogs: list[str] = []

    def on_response(response: Any) -> None:
        if len(capture.responses) >= 5000:
            capture.truncated = True
            return
        try:
            request = response.request
            headers = response.headers
            content_length = headers.get("content-length") if headers else None
            capture.responses.append({
                "url": response.url,
                "status": response.status,
                "resource_type": request.resource_type,
                "content_type": clean_text(headers.get("content-type")) if headers else "",
                "size": as_int(content_length) if content_length else None,
            })
        except Exception:
            pass

    def on_failed(request: Any) -> None:
        if len(capture.failed) >= 300:
            return
        try:
            capture.failed.append({
                "url": request.url,
                "resource_type": request.resource_type,
                "failure": clean_text(request.failure) if request.failure else "",
            })
        except Exception:
            pass

    def on_console(message: Any) -> None:
        try:
            if message.type == "error" and len(console_errors) < 30:
                console_errors.append(clean_text(message.text))
        except Exception:
            pass

    def on_page_error(error: Any) -> None:
        if len(page_errors) < 30:
            page_errors.append(clean_text(str(error)))

    def on_dialog(dialog: Any) -> None:
        try:
            if len(dialogs) < 20:
                dialogs.append(f"{dialog.type}: {clean_text(dialog.message)}")
            dialog.dismiss()
        except Exception:
            try:
                dialog.dismiss()
            except Exception:
                pass

    page.on("response", on_response)
    page.on("requestfailed", on_failed)
    page.on("console", on_console)
    page.on("pageerror", on_page_error)
    page.on("dialog", on_dialog)
    return capture, {
        "console_errors": console_errors,
        "page_errors": page_errors,
        "dialogs": dialogs,
    }


def capture_page(options: CaptureOptions) -> dict[str, Any]:
    if not options.url.lower().startswith(("http://", "https://")):
        raise SnapshotError("URL должен начинаться с http:// или https://")

    temp_root = _ensure_writable_temp()
    try:
        return _capture_impl(options)
    finally:
        if temp_root is not None:
            shutil.rmtree(temp_root, ignore_errors=True)


def _capture_impl(options: CaptureOptions) -> dict[str, Any]:
    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise SnapshotError(
            "Библиотека Playwright не установлена. Выполните:\n"
            "  py -m venv .venv\n"
            "  .\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt"
        ) from exc

    started = time.monotonic()
    warnings: list[str] = []
    browser = None
    context = None

    with sync_playwright() as playwright:
        try:
            browser, channel = _launch_browser(
                playwright,
                options.browser,
                options.headless,
                max(5000, options.timeout_ms),
            )
            context_kwargs: dict[str, Any] = {
                "viewport": {
                    "width": max(320, options.viewport_width),
                    "height": max(240, options.viewport_height),
                },
                "device_scale_factor": 1,
                "ignore_https_errors": options.ignore_https_errors,
            }
            if options.user_agent:
                context_kwargs["user_agent"] = options.user_agent
            context = browser.new_context(**context_kwargs)
            page = context.new_page()
            page.set_default_timeout(max(3000, options.timeout_ms))
            page.set_default_navigation_timeout(max(5000, options.timeout_ms))
            network, listener_info = _attach_network_listeners(page)

            response = None
            try:
                response = page.goto(
                    options.url,
                    wait_until="domcontentloaded",
                    timeout=max(5000, options.timeout_ms),
                )
            except PlaywrightTimeoutError:
                warnings.append(
                    "Навигация не завершилась за отведённое время; продолжена работа с уже загруженной страницей."
                )

            if page.url == "about:blank" and not page.content().strip():
                raise SnapshotError("Страница не загрузилась: браузер остался на пустой вкладке.")

            try:
                page.wait_for_load_state("networkidle", timeout=min(12000, max(3000, options.timeout_ms)))
            except PlaywrightTimeoutError:
                warnings.append("Сеть не перешла в состояние networkidle за 12 секунд; снимок сделан по доступному DOM.")

            if options.wait_for:
                try:
                    page.wait_for_selector(options.wait_for, state="visible", timeout=min(12000, max(3000, options.timeout_ms)))
                except PlaywrightTimeoutError:
                    warnings.append(f"Селектор ожидания не появился: {options.wait_for}")

            if options.wait_ms > 0:
                page.wait_for_timeout(options.wait_ms)

            scrolled, scroll_warnings = _auto_scroll(page, options)
            warnings.extend(scroll_warnings)

            if options.wait_ms > 0:
                page.wait_for_timeout(min(1500, max(300, options.wait_ms // 2)))

            html = page.content()
            extractor_js = EXTRACTOR_PATH.read_text(encoding="utf-8")
            try:
                extracted = page.evaluate(
                    extractor_js,
                    {"maxElements": options.max_elements, "textLimit": options.text_limit},
                )
            except Exception as exc:
                raise SnapshotError(f"Не удалось извлечь структуру DOM: {clean_text(str(exc))[:1200]}") from exc

            if not isinstance(extracted, dict):
                raise SnapshotError("Извлекатель DOM вернул неожиданный результат.")
            if extracted.get("error"):
                raise SnapshotError(f"Ошибка извлечения DOM: {extracted['error']}")
            extracted.setdefault("stats", {})["scrolled"] = scrolled

            if response is not None and response.status >= 400:
                warnings.append(f"Сервер вернул HTTP {response.status}.")

            elapsed = round(time.monotonic() - started, 2)
            return {
                "requested_url": options.url,
                "final_url": page.url,
                "http_status": response.status if response is not None else None,
                "html": html,
                "extracted": extracted,
                "browser": {
                    "name": "chromium",
                    "channel": channel,
                    "version": browser.version,
                },
                "network": {
                    "responses": network.responses,
                    "failed": network.failed,
                    "truncated": network.truncated,
                },
                "warnings": warnings,
                "console_errors": listener_info["console_errors"],
                "page_errors": listener_info["page_errors"],
                "dialogs": listener_info["dialogs"],
                "duration_seconds": elapsed,
                "captured_at": now_iso(),
                "options": options.public(),
            }
        except SnapshotError:
            raise
        except Exception as exc:
            raise SnapshotError(f"Ошибка загрузки страницы: {clean_text(str(exc))[:1500]}") from exc
        finally:
            try:
                if context is not None:
                    context.close()
            except Exception:
                pass
            try:
                if browser is not None:
                    browser.close()
            except Exception:
                pass
