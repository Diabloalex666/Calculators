#!/usr/bin/env python3
"""Включает пакет 2027-01-01. Повторный запуск ничего не меняет.

Печатает SHOULD_DEPLOY=1, если дерево изменилось и его надо закоммитить.
До 1 января по Москве выходит сразу, если не задан FORCE=1.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACK = Path(__file__).resolve().parent
FILES = PACK / "files"
MARKER = PACK / "APPLIED"
SKIP_DIRS = {
    ".git",
    "scheduled",
    "seo-agent",
    "scripts",
    "node_modules",
    "_site",
    "_live-check",
    "_design-concepts",
    "dev-preview",
    "docs",
    "worker",
    "Обновление",
}


def moscow_today() -> date:
    try:
        from zoneinfo import ZoneInfo

        return datetime.now(ZoneInfo("Europe/Moscow")).date()
    except Exception:
        return (datetime.now(timezone.utc) + timedelta(hours=3)).date()


def stems() -> list[str]:
    stems_out: list[str] = []
    for line in (PACK / "delete.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        stems_out.append(Path(line).stem)
    return stems_out


def strip_links(html: str, gone: list[str]) -> str:
    for stem in gone:
        html = re.sub(
            rf"[ \t]*<li\b[^>]*>(?:(?!</li>).)*{re.escape(stem)}(?:(?!</li>).)*</li>[ \t]*\r?\n?",
            "",
            html,
            flags=re.S,
        )
    html = re.sub(
        r"\s*<section class=\"articles-section\">\s*<h2>[^<]*</h2>\s*<ul class=\"articles-list\">\s*</ul>\s*</section>",
        "",
        html,
    )
    return html


def walk_html() -> list[Path]:
    found: list[Path] = []
    for path in ROOT.rglob("*.html"):
        if any(part in SKIP_DIRS for part in path.relative_to(ROOT).parts):
            continue
        found.append(path)
    return found


def merge_facts() -> None:
    fragment = PACK / "facts-add.json"
    target = ROOT / "seo-agent" / "facts.json"
    if not fragment.is_file() or not target.is_file():
        return
    extra = json.loads(fragment.read_text(encoding="utf-8"))
    data = json.loads(target.read_text(encoding="utf-8"))
    items = data.setdefault("items", [])
    have = {item.get("id") for item in items}
    for item in extra:
        if item.get("id") not in have:
            items.append(item)
    data["updated"] = "2027-01-01"
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def append_changelog() -> None:
    path = ROOT / "docs" / "changelog.md"
    line = (
        "- 2027-01-01 — На сайте календарь 2027, лимиты больничного 7 860,27 ₽ и страница новостей. "
        "Удалены статьи, где потолок больничного и расчётные годы указаны как для 2026. "
        "Зачем: с 1 января новый лист считают по базам 2025 и 2026. "
        "Затронуто: js/calculators.js, зарплата за период, больничный, новости, пять статей больничного. "
        "Откат: revert этого коммита. Проверка: действие Release 2027.\n"
    )
    if not path.is_file():
        path.write_text("# Журнал решений\n\n" + line, encoding="utf-8")
        return
    text = path.read_text(encoding="utf-8")
    if "2027-01-01 — На сайте календарь 2027" in text:
        return
    marker = "# Журнал решений\n"
    if text.startswith(marker):
        text = marker + "\n" + line + text[len(marker):].lstrip("\n")
        if not text.endswith("\n"):
            text += "\n"
        path.write_text(text, encoding="utf-8")
    else:
        path.write_text(line + text, encoding="utf-8")


def bump_lastmod(locs: set[str]) -> None:
    path = ROOT / "sitemap.xml"
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8")
    today = "2027-01-01"

    def repl(match: re.Match[str]) -> str:
        block = match.group(0)
        loc = match.group(1).strip()
        if loc not in locs:
            return block
        return re.sub(r"<lastmod>[^<]*</lastmod>", f"<lastmod>{today}</lastmod>", block)

    path.write_text(re.sub(r"<url>.*?</url>", repl, text, flags=re.S), encoding="utf-8")


def apply() -> int:
    if MARKER.is_file():
        print("SHOULD_DEPLOY=0")
        return 0
    force = os.environ.get("FORCE") == "1"
    today = moscow_today()
    if not force and today < date(2027, 1, 1):
        print(f"ещё {today.isoformat()}, жду 2027-01-01 по Москве")
        print("SHOULD_DEPLOY=0")
        return 0

    for src in FILES.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(FILES)
        dest = ROOT / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(src.read_bytes())

    gone = stems()
    for line in (PACK / "delete.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        (ROOT / line).unlink(missing_ok=True)

    for path in walk_html():
        original = path.read_text(encoding="utf-8")
        cleaned = strip_links(original, gone)
        if cleaned != original:
            path.write_text(cleaned, encoding="utf-8", newline="\n")

    merge_facts()
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build-sitemap.py")], cwd=ROOT, check=True)
    bump_lastmod(
        {
            "https://finraz.ru/",
            "https://finraz.ru/salary",
            "https://finraz.ru/sick",
            "https://finraz.ru/vacation",
            "https://finraz.ru/mortgage",
            "https://finraz.ru/zarplata-za-period",
            "https://finraz.ru/news",
        }
    )
    append_changelog()
    MARKER.write_text(today.isoformat() + "\n", encoding="utf-8")
    print("SHOULD_DEPLOY=1")
    return 0


if __name__ == "__main__":
    sys.exit(apply())
