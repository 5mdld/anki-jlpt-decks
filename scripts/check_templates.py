#!/usr/bin/env python3
"""Validate official v4 card templates for structural, script, and syntax consistency."""

from __future__ import annotations

import argparse
import difflib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PREFIX = "eggrolls-JLPT10k-v4"
FILES = {
    "css": f"{PREFIX}-styles.css",
    "front_jp_zh": f"{PREFIX}-日-中-front.html",
    "back_jp_zh": f"{PREFIX}-日-中-back.html",
    "front_zh_jp": f"{PREFIX}-中-日-front.html",
    "back_zh_jp": f"{PREFIX}-中-日-back.html",
}
MACOS_JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
SCRIPT_RE = re.compile(r"<script>([\s\S]*?)</script>")
DECK_MONTH_RE = re.compile(r"--deck-month:\s*['\"]?(v\d{2}\.\d{2})['\"]?\s*;")


def extract_single_script(html: str, label: str) -> str:
    matches = SCRIPT_RE.findall(html)
    if len(matches) != 1:
        raise ValueError(f"{label}: expected exactly 1 <script> block, found {len(matches)}")
    script = matches[0].strip()
    if not script:
        raise ValueError(f"{label}: <script> block is empty")
    return script


def check_js_syntax(js_source: str, label: str) -> str:
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as tmp:
        tmp.write(js_source)
        tmp.flush()

        node = shutil.which("node")
        if node:
            res = subprocess.run([node, "--check", tmp.name], capture_output=True, text=True)
            if res.returncode != 0:
                detail = (res.stderr or res.stdout).strip()
                raise ValueError(f"{label}: JavaScript syntax check failed (node):\n{detail}")
            return "node --check"

        if MACOS_JSC.is_file():
            expr = f"new Function(readFile({json.dumps(tmp.name)}))"
            res = subprocess.run([str(MACOS_JSC), "-e", expr], capture_output=True, text=True)
            if res.returncode != 0:
                detail = (res.stderr or res.stdout).strip()
                raise ValueError(f"{label}: JavaScript syntax check failed (jsc):\n{detail}")
            return "WebKit jsc"

    print("warning: neither 'node' nor macOS 'jsc' found; skipped JS syntax check", file=sys.stderr)
    return "skipped"


def validate_templates(templates_dir: Path, notes_path: Path | None = None) -> None:
    if not templates_dir.is_dir():
        raise ValueError(f"Templates directory not found: {templates_dir}")

    contents: dict[str, str] = {}
    for key, filename in FILES.items():
        path = templates_dir / filename
        if not path.is_file():
            raise ValueError(f"Missing template file: {path}")
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            raise ValueError(f"Empty template file: {path}")
        contents[key] = text

    if ":root" not in contents["css"] or "@font-face" not in contents["css"]:
        raise ValueError(f"{FILES['css']}: missing :root config block or @font-face rules")

    deck_month_match = DECK_MONTH_RE.search(contents["css"])
    if not deck_month_match:
        raise ValueError(f"{FILES['css']}: missing valid --deck-month (expected format 'vYY.MM')")
    deck_month = deck_month_match.group(1)

    resolved_notes = notes_path if notes_path is not None else templates_dir.parent / "notes.csv"
    notes_summary = f"deck-month {deck_month}"
    if resolved_notes.is_file():
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import diff_notes

        notes_version = diff_notes.extract_version(resolved_notes)
        expected_month = f"v{notes_version.lstrip('v')[:5]}"
        if deck_month != expected_month:
            raise ValueError(
                f"{FILES['css']}: --deck-month is {deck_month!r}, but {resolved_notes.name} version is {notes_version!r} (expected {expected_month!r})"
            )
        notes_summary = f"deck-month {deck_month} matches {resolved_notes.name} ({notes_version})"

    zh_jp_lines = contents["front_zh_jp"].splitlines()
    if len(zh_jp_lines) < 4 or zh_jp_lines[3].strip() != "{{#Alt2}}":
        actual = zh_jp_lines[3].strip() if len(zh_jp_lines) >= 4 else "<EOF>"
        raise ValueError(
            f"{FILES['front_zh_jp']}: line 4 must be '{{{{#Alt2}}}}' (default closed & README contract), got {actual!r}"
        )

    if "{{^Alt1}}" not in contents["front_jp_zh"]:
        raise ValueError(f"{FILES['front_jp_zh']}: missing '{{{{^Alt1}}}}' guard")

    for back_key in ("back_jp_zh", "back_zh_jp"):
        back_html = contents[back_key]
        if 'id="jlpt-back"' not in back_html:
            raise ValueError(f"{FILES[back_key]}: missing #jlpt-back container")
        if "window.jlptV4StartCard" not in back_html:
            raise ValueError(f"{FILES[back_key]}: missing window.jlptV4StartCard invocation")

    js_jp_zh = extract_single_script(contents["front_jp_zh"], FILES["front_jp_zh"])
    js_zh_jp = extract_single_script(contents["front_zh_jp"], FILES["front_zh_jp"])

    if "window.jlptV4StartCard = startCard" not in js_jp_zh:
        raise ValueError(f"{FILES['front_jp_zh']}: missing window.jlptV4StartCard export")

    if js_jp_zh != js_zh_jp:
        diff = "".join(
            difflib.unified_diff(
                js_jp_zh.splitlines(keepends=True),
                js_zh_jp.splitlines(keepends=True),
                fromfile=FILES["front_jp_zh"],
                tofile=FILES["front_zh_jp"],
                n=3,
            )
        )
        preview = "\n".join(diff.splitlines()[:40])
        raise ValueError(f"Front template <script> blocks differ:\n{preview}")

    engine = check_js_syntax(js_jp_zh, FILES["front_jp_zh"])
    line_count = len(js_jp_zh.splitlines())
    print(f"Templates OK: 5 files verified, {notes_summary}, shared script {line_count} lines identical, JS syntax checked via {engine}.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "templates_dir",
        nargs="?",
        type=Path,
        default=Path("deck-source/templates"),
        help="path to templates directory (default: deck-source/templates)",
    )
    parser.add_argument(
        "--notes",
        type=Path,
        default=None,
        help="path to notes.csv for --deck-month check (default: <templates_dir>/../notes.csv if present)",
    )
    args = parser.parse_args()
    try:
        validate_templates(args.templates_dir, args.notes)
        return 0
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
