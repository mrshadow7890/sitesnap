from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

VERSION = "1.1.0"
SCHEMA_VERSION = "1.1"


def clean_text(value: object, limit: int | None = None) -> str:
    """Normalize whitespace and remove invisible formatting characters."""
    if value is None:
        return ""
    text = str(value)
    text = text.replace("\x00", " ").replace("\u00a0", " ")
    text = re.sub(r"[\u200b-\u200f\u202a-\u202e\ufeff]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if limit is not None and len(text) > limit:
        if limit <= 1:
            return text[:limit]
        return text[: limit - 1].rstrip() + "…"
    return text


def clip(text: object, limit: int) -> str:
    return clean_text(text, limit=limit)


def as_int(value: object, default: int = 0) -> int:
    try:
        return int(float(value))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def as_float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def box_area(box: object) -> float:
    if not isinstance(box, dict):
        return 0.0
    return max(0.0, as_float(box.get("width"))) * max(0.0, as_float(box.get("height")))


def format_box(box: object) -> str:
    if not isinstance(box, dict):
        return "(0, 0, 0, 0)"
    values = [as_float(box.get(key)) for key in ("x", "y", "width", "height")]
    rounded = [str(int(v)) if v.is_integer() else f"{v:.1f}" for v in values]
    return f"({rounded[0]}, {rounded[1]}, {rounded[2]}, {rounded[3]})"


def format_number(value: object) -> str:
    number = as_int(value)
    return f"{number:,}".replace(",", " ")


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def timestamp_for_folder() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def safe_name(value: str, fallback: str = "page") -> str:
    text = clean_text(value, limit=120)
    text = re.sub(r"[^\w.\-]+", "_", text, flags=re.UNICODE)
    text = text.strip(" ._-")
    text = re.sub(r"_+", "_", text)
    if not text:
        return fallback
    reserved = {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
    if text.upper() in reserved:
        text = f"_{text}"
    return text[:100]


def host_slug(url: str) -> str:
    try:
        parsed = urlparse(url)
        host = parsed.hostname or parsed.netloc or "page"
        if parsed.port:
            host = f"{host}_{parsed.port}"
    except ValueError:
        host = "page"
    return safe_name(host, "page")


def unique_output_dir(root: Path, base_name: str) -> Path:
    candidate = root / base_name
    if not candidate.exists():
        return candidate
    for index in range(2, 1000):
        candidate = root / f"{base_name}_{index}"
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"Не удалось подобрать свободную папку для {base_name}")


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    temporary.replace(path)


def atomic_write_json(path: Path, data: object) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    atomic_write_text(path, text)
