"""Pre-publish safety and syntax verifier for the public SamNet Radar repository."""
from __future__ import annotations

import py_compile
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXT_EXTS = {".py", ".html", ".js", ".css", ".md", ".yml", ".yaml", ".json", ".csv", ".conf", ".service", ".example", ""}
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules"}

# Build leak patterns without embedding sensitive literals verbatim in source
LEAK_PATTERNS = {
    "private_lan_subnet": re.compile(r"\b10\.0\.0\.\d+\b"),
    "home_wan_ip": re.compile(r"\b76\.183\.\d+\.\d+\b"),
    "adsense_client": re.compile(r"ca-" + r"pub-\d+"),
    "adsense_slot": re.compile(r"442664" + r"3433"),
    "personal_email": re.compile(r"98" + r"samh", re.IGNORECASE),
    "github_token": re.compile(r"(gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    "private_key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}


def scan_files() -> list[str]:
    findings: list[str] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() in {".sqlite3", ".db", ".png", ".jpg", ".jpeg", ".webp"}:
            if path.suffix.lower() in {".sqlite3", ".db"}:
                findings.append(f"Binary database file present in repo: {path.relative_to(ROOT)}")
            continue
        if path.suffix.lower() not in TEXT_EXTS and not path.name.startswith("."):
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel = path.relative_to(ROOT)
        for name, rx in LEAK_PATTERNS.items():
            if rx.search(content):
                findings.append(f"[{name}] match in {rel}")
    return findings


def compile_python() -> list[str]:
    errors: list[str] = []
    for py_file in ROOT.rglob("*.py"):
        if any(part in SKIP_DIRS for part in py_file.parts):
            continue
        try:
            py_compile.compile(str(py_file), doraise=True)
        except py_compile.PyCompileError as exc:
            errors.append(f"Compile error in {py_file.relative_to(ROOT)}: {exc}")
    return errors


def main() -> int:
    findings = scan_files()
    compile_errors = compile_python()
    if findings or compile_errors:
        for item in findings + compile_errors:
            print("FAIL:", item, file=sys.stderr)
        return 1
    print("OK: Zero sensitive leaks and all Python files compile cleanly.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
