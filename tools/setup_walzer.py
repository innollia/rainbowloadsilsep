"""Sets up the Walzer engine (https://github.com/DominikScholz/walzer, MIT) for olmuse's music drafts.

  python tools/setup_walzer.py

Clones the pinned commit into asset_engine/walzer (ignored by git), installs its npm packages without their install
scripts, builds its JavaScript parser and bundles asset_engine/walzer_render.ts into scripts/olmuse-render.mjs, the
one file asset_engine/walzer.py runs. Safe to run again: it starts over from a clean checkout.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = ROOT / "asset_engine" / "walzer"
REPO = "https://github.com/DominikScholz/walzer"
COMMIT = "45fb9de26cd9ab716c5fda67b9acb0ff6dddb4ea"
NPM = "npm.cmd" if sys.platform == "win32" else "npm"
NPX = "npx.cmd" if sys.platform == "win32" else "npx"


def run(*args, cwd=HOME):
    print(">", " ".join(args))
    subprocess.run(list(args), cwd=cwd, check=True)


def main() -> int:
    if HOME.exists():
        shutil.rmtree(HOME)
    HOME.mkdir(parents=True)
    run("git", "init", "-q")
    run("git", "fetch", "-q", "--depth", "1", REPO, COMMIT)
    run("git", "checkout", "-q", "FETCH_HEAD")
    run(NPM, "ci", "--ignore-scripts", "--no-audit", "--no-fund")
    run("node", "scripts/build-parser.mjs")
    shutil.copy(ROOT / "asset_engine" / "walzer_render.ts", HOME / "scripts" / "olmuse-render.ts")
    run(NPX, "esbuild", "scripts/olmuse-render.ts", "--bundle", "--platform=node", "--format=esm", "--target=node22",
        "--outfile=scripts/olmuse-render.mjs", "--log-level=warning")
    print("walzer ready:", HOME / "scripts" / "olmuse-render.mjs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
