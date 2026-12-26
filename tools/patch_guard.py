#!/usr/bin/env python3
"""
patch_guard.py — Zero-dependency surgical search/replace applicator with ACI syntax guardrails.

Inspired by Aider's SEARCH/REPLACE edit format and SWE-agent's Agent-Computer Interface (ACI):
- Rejects ambiguous matches (>1 occurrence) instead of silently patching the wrong block.
- On mismatch, reports the closest line window with similarity score so the agent can self-correct.
- Automatically syntax-checks modified files (Python AST, JSON, JS via node --check) and rolls back
  atomically if the edit introduces a syntax error.

Usage:
  python3 tools/patch_guard.py apply --patch changes.patch [--dry-run] [--no-syntax-check]
  python3 tools/patch_guard.py replace --file app.py --search "old" --replace "new" [--dry-run]
"""

from __future__ import annotations

import argparse
import ast
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple


BLOCK_RE = re.compile(
    r"^(?P<path>[^\n`]+?)\n"
    r"(?:```[^\n]*\n)?"
    r"<<<<<<< SEARCH\n"
    r"(?P<search>.*?)\n"
    r"=======\n"
    r"(?:(?P<replace>.*?)\n)?"
    r">>>>>>> REPLACE"
    r"(?:\n```)?",
    re.MULTILINE | re.DOTALL,
)


@dataclass
class PatchBlock:
    file_path: str
    search: str
    replace: str


@dataclass
class PatchResult:
    file_path: str
    ok: bool
    message: str
    diff: str = ""
    rolled_back: bool = False


def parse_patch_blocks(patch_text: str) -> List[PatchBlock]:
    blocks: List[PatchBlock] = []
    for match in BLOCK_RE.finditer(patch_text):
        path = match.group("path").strip()
        if path.startswith("```"):
            continue
        blocks.append(
            PatchBlock(
                file_path=path,
                search=match.group("search"),
                replace=match.group("replace") or "",
            )
        )
    return blocks


def find_closest_window(content: str, search: str) -> Tuple[int, float, str]:
    content_lines = content.splitlines()
    search_lines = search.splitlines()
    if not content_lines or not search_lines:
        return (1, 0.0, "")

    window = max(1, len(search_lines))
    best_line = 1
    best_ratio = 0.0
    best_snippet = ""

    for i in range(0, max(1, len(content_lines) - window + 1)):
        candidate = "\n".join(content_lines[i : i + window])
        ratio = difflib.SequenceMatcher(None, search, candidate).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best_line = i + 1
            best_snippet = candidate

    return (best_line, round(best_ratio, 3), best_snippet)


def check_syntax(file_path: Path, content: str) -> Tuple[bool, str]:
    suffix = file_path.suffix.lower()
    if suffix == ".py":
        try:
            ast.parse(content, filename=str(file_path))
            return (True, "python ast ok")
        except SyntaxError as exc:
            return (False, f"Python SyntaxError at line {exc.lineno}: {exc.msg}")
    if suffix == ".json":
        try:
            json.loads(content)
            return (True, "json ok")
        except json.JSONDecodeError as exc:
            return (False, f"JSONDecodeError at line {exc.lineno}: {exc.msg}")
    if suffix in {".js", ".mjs", ".cjs"} and shutil.which("node"):
        try:
            proc = subprocess.run(
                ["node", "--check", str(file_path)],
                capture_output=True,
                text=True,
                timeout=10,
            )
        except subprocess.TimeoutExpired:
            return (False, "Node syntax check timed out after 10s")
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip().splitlines()[:3]
            return (False, "Node syntax error: " + " | ".join(err))
        return (True, "node --check ok")
    return (True, f"no syntax checker for {suffix or 'plain file'}")


def apply_single_block(
    block: PatchBlock,
    root: Path,
    dry_run: bool = False,
    syntax_check: bool = True,
) -> PatchResult:
    root_resolved = root.resolve()
    target = (root_resolved / block.file_path).resolve()
    if not target.is_relative_to(root_resolved):
        return PatchResult(block.file_path, False, f"Path traversal rejected: {block.file_path} escapes --root")
    if not target.exists():
        return PatchResult(block.file_path, False, f"File not found: {block.file_path}")

    original = target.read_text(encoding="utf-8")
    count = original.count(block.search)

    if count == 0:
        line_no, ratio, snippet = find_closest_window(original, block.search)
        preview = snippet[:240].replace("\n", "\\n")
        return PatchResult(
            block.file_path,
            False,
            f"SEARCH block not found. Closest match at line {line_no} (similarity={ratio}): {preview}",
        )
    if count > 1:
        return PatchResult(
            block.file_path,
            False,
            f"Ambiguous SEARCH block: matched {count} times. Add 2-3 surrounding context lines.",
        )

    updated = original.replace(block.search, block.replace, 1)
    diff_lines = list(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            updated.splitlines(keepends=True),
            fromfile=f"a/{block.file_path}",
            tofile=f"b/{block.file_path}",
        )
    )
    diff_text = "".join(diff_lines)

    if dry_run:
        if syntax_check and target.suffix.lower() in {".py", ".json"}:
            ok, msg = check_syntax(target, updated)
            if not ok:
                return PatchResult(block.file_path, False, f"Dry-run failed syntax check: {msg}", diff=diff_text)
        return PatchResult(block.file_path, True, "Dry-run OK (unique match)", diff=diff_text)

    target.write_text(updated, encoding="utf-8")
    if syntax_check:
        ok, msg = check_syntax(target, updated)
        if not ok:
            target.write_text(original, encoding="utf-8")
            return PatchResult(
                block.file_path,
                False,
                f"Syntax check failed; rolled back atomically: {msg}",
                diff=diff_text,
                rolled_back=True,
            )

    return PatchResult(block.file_path, True, "Applied and verified", diff=diff_text)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Surgical SEARCH/REPLACE patch applicator with syntax rollback.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_apply = sub.add_parser("apply", help="Apply SEARCH/REPLACE blocks from a patch file or stdin ('-').")
    p_apply.add_argument("--patch", required=True, help="Path to patch file or '-' for stdin")
    p_apply.add_argument("--root", default=".", help="Workspace root directory")
    p_apply.add_argument("--dry-run", action="store_true", help="Validate without writing files")
    p_apply.add_argument("--no-syntax-check", action="store_true", help="Skip post-edit syntax verification")
    p_apply.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    p_rep = sub.add_parser("replace", help="Apply a single inline search/replace to one file.")
    p_rep.add_argument("--file", required=True, help="Target file path")
    p_rep.add_argument("--search", required=True, help="Exact search string")
    p_rep.add_argument("--replace", required=True, help="Replacement string")
    p_rep.add_argument("--root", default=".", help="Workspace root directory")
    p_rep.add_argument("--dry-run", action="store_true", help="Validate without writing")
    p_rep.add_argument("--no-syntax-check", action="store_true", help="Skip syntax check")
    p_rep.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()

    if args.cmd == "apply":
        patch_text = sys.stdin.read() if args.patch == "-" else Path(args.patch).read_text(encoding="utf-8")
        blocks = parse_patch_blocks(patch_text)
        if not blocks:
            print("No valid SEARCH/REPLACE blocks found in patch.", file=sys.stderr)
            return 2
    else:
        blocks = [PatchBlock(file_path=args.file, search=args.search, replace=args.replace)]

    results = [
        apply_single_block(
            blk,
            root=root,
            dry_run=args.dry_run,
            syntax_check=not args.no_syntax_check,
        )
        for blk in blocks
    ]

    all_ok = all(r.ok for r in results)
    if args.json:
        print(
            json.dumps(
                {
                    "ok": all_ok,
                    "dry_run": args.dry_run,
                    "results": [
                        {
                            "file": r.file_path,
                            "ok": r.ok,
                            "message": r.message,
                            "rolled_back": r.rolled_back,
                        }
                        for r in results
                    ],
                },
                indent=2,
            )
        )
    else:
        for r in results:
            status = "OK" if r.ok else "FAIL"
            print(f"[{status}] {r.file_path}: {r.message}")
            if r.diff and r.ok:
                print(r.diff.rstrip())

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
