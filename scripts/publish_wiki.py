"""Publish docs/wiki/*.md cleanly to the GitHub Wiki repository (.wiki.git)."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WIKI_SRC = ROOT / "docs" / "wiki"
WIKI_REMOTE = "https://github.com/SamNet-dev/samnet-radar.wiki.git"
REPO_WEB = "https://github.com/SamNet-dev/samnet-radar"


def transform_for_wiki(text: str) -> str:
    text = text.replace("(../../NOTICE)", f"({REPO_WEB}/blob/main/NOTICE)")
    text = text.replace("(../../data/)", f"({REPO_WEB}/tree/main/data)")
    # Convert local chapter.md links into GitHub Wiki page slugs
    text = re.sub(r"\((Home|0[1-6]-[A-Za-z0-9-]+)\.md\)", r"(\1)", text)
    return text


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        proc = subprocess.run(["git", "clone", WIKI_REMOTE, str(tmp_dir)], capture_output=True, text=True)
        if proc.returncode != 0:
            print("Wiki git repository is not initialized yet.")
            print("Open https://github.com/SamNet-dev/samnet-radar/wiki in your browser, click 'Create the first page' -> 'Save Page', then re-run this script.")
            return 1

        for md in WIKI_SRC.glob("*.md"):
            dest = tmp_dir / md.name
            dest.write_text(transform_for_wiki(md.read_text(encoding="utf-8")), encoding="utf-8")

        subprocess.run(["git", "-C", str(tmp_dir), "config", "user.name", "SamNet-dev"], check=True)
        subprocess.run(["git", "-C", str(tmp_dir), "config", "user.email", "sam@samnet.dev"], check=True)
        subprocess.run(["git", "-C", str(tmp_dir), "add", "."], check=True)
        status = subprocess.run(["git", "-C", str(tmp_dir), "status", "--porcelain"], capture_output=True, text=True, check=True)
        if not status.stdout.strip():
            print("Wiki is already up to date.")
            return 0
        subprocess.run(["git", "-C", str(tmp_dir), "commit", "-m", "docs: publish SamNet Radar build guide wiki"], check=True)
        subprocess.run(["git", "-C", str(tmp_dir), "push"], check=True)
        print("Published wiki pages cleanly to https://github.com/SamNet-dev/samnet-radar/wiki")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
