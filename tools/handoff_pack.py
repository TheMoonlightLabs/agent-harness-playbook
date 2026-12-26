#!/usr/bin/env python3
"""
handoff_pack.py — Structured, verifiable multi-agent task handoff pack generator & validator.

Prevents lossy "telephone game" handoffs between orchestrators, workers, and reviewers by bundling:
- Explicit task_id, goal, owner_from -> owner_to, and file ownership list
- Git diff stat (when inside a git repo)
- Verification command + exit status
- Open questions / blockers
- SHA-256 integrity digest over the payload

Usage:
  python3 tools/handoff_pack.py create --task-id T-42 --goal "Add rate limiter" \
      --from-agent @worker --to-agent @reviewer --files src/limit.py tests/test_limit.py \
      --verify-cmd "python3 -m unittest" --verify-passed --out handoff.json
  python3 tools/handoff_pack.py verify --file handoff.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional


REQUIRED_FIELDS = [
    "schema_version",
    "task_id",
    "goal",
    "from_agent",
    "to_agent",
    "files_touched",
    "verification_cmd",
    "verification_passed",
    "next_action",
]


def compute_digest(payload: Dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def get_git_diff_stat(root: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "diff", "HEAD", "--stat"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


def create_pack(
    task_id: str,
    goal: str,
    from_agent: str,
    to_agent: str,
    files_touched: List[str],
    verification_cmd: str,
    verification_passed: bool,
    next_action: str,
    open_questions: Optional[List[str]] = None,
    root: Optional[Path] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "schema_version": "1.0",
        "created_at_utc": int(time.time()),
        "task_id": task_id,
        "goal": goal,
        "from_agent": from_agent,
        "to_agent": to_agent,
        "files_touched": files_touched,
        "git_diff_stat": get_git_diff_stat(root or Path.cwd()),
        "verification_cmd": verification_cmd,
        "verification_passed": bool(verification_passed),
        "open_questions": open_questions or [],
        "next_action": next_action,
    }
    digest = compute_digest(payload)
    return {"payload": payload, "sha256": digest}


def verify_pack(pack: Dict[str, Any], require_verified: bool = True) -> Dict[str, Any]:
    errors: List[str] = []
    if "payload" not in pack or "sha256" not in pack:
        return {"ok": False, "errors": ["Missing 'payload' or 'sha256' envelope."]}

    payload = pack["payload"]
    if not isinstance(payload, dict):
        return {"ok": False, "errors": ["'payload' must be a JSON object."]}

    expected_digest = compute_digest(payload)
    if pack["sha256"] != expected_digest:
        errors.append(f"SHA-256 mismatch: expected {expected_digest[:12]}..., got {str(pack['sha256'])[:12]}...")

    for field in REQUIRED_FIELDS:
        if field not in payload:
            errors.append(f"Missing required field: {field}")

    files_touched = payload.get("files_touched")
    if not isinstance(files_touched, list) or not files_touched or not all(isinstance(x, str) for x in files_touched):
        errors.append("files_touched must be a non-empty list of file paths (explicit ownership).")

    if require_verified and not payload.get("verification_passed"):
        errors.append("verification_passed is False; refusing unverified handoff.")

    return {"ok": len(errors) == 0, "errors": errors, "task_id": payload.get("task_id")}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Create or verify structured multi-agent handoff packs.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_create = sub.add_parser("create", help="Create a signed-digest handoff pack JSON file.")
    p_create.add_argument("--task-id", required=True)
    p_create.add_argument("--goal", required=True)
    p_create.add_argument("--from-agent", required=True)
    p_create.add_argument("--to-agent", required=True)
    p_create.add_argument("--files", nargs="+", required=True)
    p_create.add_argument("--verify-cmd", required=True)
    p_create.add_argument("--verify-passed", action="store_true")
    p_create.add_argument("--next-action", default="Review diff and run verification command.")
    p_create.add_argument("--question", action="append", default=[])
    p_create.add_argument("--out", default="-", help="Output path or '-' for stdout")

    p_ver = sub.add_parser("verify", help="Verify a handoff pack JSON file.")
    p_ver.add_argument("--file", required=True)
    p_ver.add_argument("--allow-unverified", action="store_true")

    args = parser.parse_args(argv)

    if args.cmd == "create":
        pack = create_pack(
            task_id=args.task_id,
            goal=args.goal,
            from_agent=args.from_agent,
            to_agent=args.to_agent,
            files_touched=args.files,
            verification_cmd=args.verify_cmd,
            verification_passed=args.verify_passed,
            next_action=args.next_action,
            open_questions=args.question,
        )
        rendered = json.dumps(pack, indent=2) + "\n"
        if args.out == "-":
            print(rendered, end="")
        else:
            Path(args.out).write_text(rendered, encoding="utf-8")
            print(f"Wrote handoff pack to {args.out} (sha256={pack['sha256'][:12]}...)")
        return 0

    try:
        data = json.loads(Path(args.file).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "errors": [f"Failed to load handoff pack: {exc}"]}, indent=2))
        return 1
    result = verify_pack(data, require_verified=not args.allow_unverified)
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
