"""Make game sounds with olmuse from a shell, without the page (docs/ASSET_BACKEND_SPEC.md J, the shell lane).

  python tools/olmuse_make.py --ai claude --out DIR --kind sfx --name jump --description "a short springy jump"
  python tools/olmuse_make.py --ai codex --out DIR --items items.json [--drafts 2] [--game "..."] [--style "..."]

Each `--ai` name is its own owner on the API (acct:jam-<name>), so every caller gets the same daily cap and the same
place in the queue's turns. It signs its own token on this PC with the API's key (asset_token.load_secret) for the
first email of OLMUSE_GEN_CLAUDE_ACCOUNTS: those calls run on this PC's Claude CLI and cost no credits. It talks to
the local API (127.0.0.1, OLMUSE_API_PORT else 8502) and writes, per draft, DIR/<id>[_k].wav and DIR/<id>[_k].json
(the patch, its measurements and issues). items.json is a list of {id, name, kind: sfx|amb|music, description,
when?, seconds?, loop?, bpm?}. It ends 0 when every draft came back, 1 when any failed, 2 on a refused request.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import asset_token  # noqa: E402

ORIGIN = "https://olmuse.app"
NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,23}$")
WAIT = 900  # seconds a batch may take before the tool gives up on it (the jobs go on on the server)


def board_env(name: str) -> str:
    import os
    value = os.environ.get(name, "").strip()
    if value:
        return value
    path = Path.home() / ".all-tomorrow" / "olmuse-board.env"
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        key, _, val = line.removeprefix("export ").partition("=")
        if key.strip() == name:
            return val.strip().strip("'\"")
    return ""


def token(ai: str) -> str:
    email = next((e.strip() for e in board_env("OLMUSE_GEN_CLAUDE_ACCOUNTS").split(",") if e.strip()), "")
    if not email:
        raise SystemExit("OLMUSE_GEN_CLAUDE_ACCOUNTS is not set on this PC; the shell lane has no account to run on")
    payload = asset_token.payload_for("acct", f"acct:jam-{ai}", email, "en", time.time())
    return asset_token.sign(payload, asset_token.load_secret())


class Api:
    def __init__(self, ai: str):
        self.base = f"http://127.0.0.1:{asset_token.api_port()}/api/asset"
        self.ai, self.tok, self.made = ai, token(ai), time.time()

    def call(self, method: str, path: str, body=None, raw: bool = False):
        if time.time() - self.made > asset_token.TTL - 120:
            self.tok, self.made = token(self.ai), time.time()
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={
            "Authorization": "Bearer " + self.tok, "Origin": ORIGIN, "Content-Type": "application/json"})
        for _ in range(6):
            try:
                with urllib.request.urlopen(req, timeout=60) as res:
                    out = res.read()
                    return out if raw else json.loads(out)
            except urllib.error.HTTPError as exc:
                said = json.loads(exc.read() or b"{}").get("error", {})
                if exc.code in (429, 503) and said.get("code") in ("rate", "busy"):
                    time.sleep(min(30, float(said.get("retry_after") or 2)))
                    continue
                raise SystemExit(f"{method} {path}: {exc.code} {said.get('code')}: {said.get('message')}") from None
        raise SystemExit(f"{method} {path}: still busy")


def items_from(args) -> list[dict]:
    if args.items:
        raw = json.loads(Path(args.items).read_text(encoding="utf-8"))
    else:
        raw = [{"id": args.id or re.sub(r"[^a-z0-9_]+", "_", args.name.lower()).strip("_") or "sound", "name": args.name,
                "kind": args.kind, "description": args.description, "when": args.when, "seconds": args.seconds,
                "loop": args.loop, "bpm": args.bpm}]
    items = []
    for i, r in enumerate(raw):
        kind = r.get("kind") or "sfx"
        items.append({"ref": f"i{i}", "mode": "make", "kind": kind, "loop": bool(r.get("loop", kind != "sfx")),
                      "id": str(r.get("id") or f"sound{i}")[:64], "name": str(r.get("name") or r.get("id") or "")[:80],
                      "when": str(r.get("when") or "")[:300], "description": str(r.get("description") or "")[:2000],
                      "seconds": r.get("seconds"), "bpm": r.get("bpm"), "references": [], "style_ref": None,
                      "base": None, "change": ""})
    return items


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ai", required=True, help="who asks: claude, codex, agy, ... (each its own cap)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--items")
    ap.add_argument("--kind", choices=("sfx", "amb", "music"), default="sfx")
    ap.add_argument("--id", default="")
    ap.add_argument("--name", default="")
    ap.add_argument("--description", default="")
    ap.add_argument("--when", default="")
    ap.add_argument("--seconds", type=float)
    ap.add_argument("--bpm", type=float)
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--drafts", type=int, default=1, choices=(1, 2, 3, 4))
    ap.add_argument("--game", default="game jam game")
    ap.add_argument("--style", default="")
    ap.add_argument("--platform", choices=("mobile", "console", "wide"), default="wide")
    args = ap.parse_args()
    if not NAME.match(args.ai):
        raise SystemExit("--ai is a short lowercase name (letters, digits, - and _)")
    if not args.items and not (args.name and args.description):
        raise SystemExit("give --items FILE, or --name and --description")
    items, out = items_from(args), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    api = Api(args.ai)
    quote = api.call("GET", f"/quote?items={len(items)}&drafts={args.drafts}")
    if not quote.get("ok"):
        print(f"refused: {quote.get('reason')} (room {quote.get('room')}, left today {quote.get('left_today')})")
        return 2
    sent = api.call("POST", "/jobs", {
        "request_id": str(uuid.uuid4()), "expect_credits": quote["credits"], "drafts": args.drafts, "lang": "en",
        "project": {"game": args.game[:200], "style": args.style[:1000], "platform": args.platform},
        "examples": [], "items": items})
    jobs = {j["id"]: j for j in sent["jobs"]}
    names = {it["ref"]: it["id"] for it in items}
    print(f"queued {len(jobs)} draft(s) for {args.ai}; free={sent['quote'].get('free')}")
    left, failed, until = set(jobs), 0, time.time() + WAIT
    while left and time.time() < until:
        time.sleep(4)
        for view in api.call("POST", "/jobs/status", {"ids": sorted(left)})["jobs"]:
            if view["status"] in ("queued", "running"):
                continue
            left.discard(view["id"])
            stem = names.get(view.get("ref"), view["id"]) + (f"_{view['k']}" if view.get("n", 1) > 1 else "")
            if view["status"] != "done":
                failed += 1
                print(f"{stem}: {view['status']} {(view.get('error') or {}).get('message', '')}")
                continue
            (out / f"{stem}.wav").write_bytes(api.call("GET", f"/jobs/{view['id']}/sound", raw=True))
            done = api.call("POST", "/jobs/status", {"ids": [view["id"]]})["jobs"][0]
            r = done.get("result") or {}
            (out / f"{stem}.json").write_text(json.dumps({k: r.get(k) for k in (
                "seconds", "bpm", "source", "model", "measure", "issues", "repairs", "sources")}, ensure_ascii=False, indent=1),
                encoding="utf-8")
            print(f"{stem}.wav {r.get('seconds')}s issues={[i.get('id') for i in r.get('issues') or []]}")
    if left:
        print(f"{len(left)} draft(s) still running after {WAIT}s; ids: {' '.join(sorted(left))}")
    return 1 if failed or left else 0


if __name__ == "__main__":
    sys.exit(main())
