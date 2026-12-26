#!/usr/bin/env python3
"""
context_budget.py — Token-budgeted RepoMap generator & AGENTS.md context-hygiene linter.

Inspired by Aider's Repository Map and Claude Code's deterministic vs non-deterministic instruction split:
- Extracts classes, functions, and exports from Python (via AST) and JS/TS/Go/Rust (via regex).
- Ranks files by cross-file symbol references so the most central modules fit inside --max-tokens.
- Lints AGENTS.md / CLAUDE.md for bloat, vague non-deterministic rules, and missing verification commands.

Usage:
  python3 tools/context_budget.py repomap --root . --max-tokens 1000
  python3 tools/context_budget.py lint-agents --file AGENTS.md
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple


IGNORE_DIRS = {
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    ".next",
    ".cache",
}

JS_EXPORT_RE = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:function|class|const|let)\s+([A-Za-z_][A-Za-z0-9_]*)",
    re.MULTILINE,
)
GO_FUNC_RE = re.compile(r"^\s*(?:func\s+(?:\([^)]+\)\s*)?|type\s+)([A-Za-z_][A-Za-z0-9_]*)", re.MULTILINE)
RUST_ITEM_RE = re.compile(r"^\s*(?:pub\s+)?(?:async\s+)?(?:fn|struct|enum|trait)\s+([A-Za-z_][A-Za-z0-9_]*)", re.MULTILINE)


@dataclass
class FileSymbols:
    rel_path: str
    symbols: List[str] = field(default_factory=list)
    identifiers: Set[str] = field(default_factory=set)
    score: float = 0.0


def estimate_tokens(text: str) -> int:
    # Conservative ~4 chars/token approximation for code.
    return max(1, (len(text) + 3) // 4)


def extract_python_symbols(text: str) -> Tuple[List[str], Set[str]]:
    symbols: List[str] = []
    names: Set[str] = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return (symbols, names)

    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            symbols.append(f"class {node.name}")
            names.add(node.name)
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and not item.name.startswith("__"):
                    args = [a.arg for a in item.args.args if a.arg != "self"]
                    symbols.append(f"  def {item.name}({', '.join(args)})")
                    names.add(item.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [a.arg for a in node.args.args]
            symbols.append(f"def {node.name}({', '.join(args)})")
            names.add(node.name)
    return (symbols, names)


def extract_regex_symbols(text: str, suffix: str) -> Tuple[List[str], Set[str]]:
    pattern = JS_EXPORT_RE if suffix in {".js", ".mjs", ".ts", ".tsx", ".jsx"} else GO_FUNC_RE if suffix == ".go" else RUST_ITEM_RE
    found = pattern.findall(text)
    seen: Set[str] = set()
    ordered: List[str] = []
    for name in found:
        if name not in seen:
            seen.add(name)
            ordered.append(name)
    return (ordered, seen)


def build_repomap(root: Path, max_tokens: int = 1000) -> Tuple[str, Dict[str, int]]:
    files: List[FileSymbols] = []
    raw_texts: Dict[str, str] = {}

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in sorted(dirnames) if d not in IGNORE_DIRS]
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            suffix = fpath.suffix.lower()
            if suffix not in {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs"}:
                continue
            rel = str(fpath.relative_to(root))
            try:
                text = fpath.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            raw_texts[rel] = text
            if suffix == ".py":
                syms, names = extract_python_symbols(text)
            else:
                syms, names = extract_regex_symbols(text, suffix)
            files.append(FileSymbols(rel_path=rel, symbols=syms, identifiers=names))

    # Pre-tokenize each file into word-boundary identifier sets for O(F) lookup.
    file_tokens: Dict[str, Set[str]] = {
        rel: set(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]{3,}\b", txt))
        for rel, txt in raw_texts.items()
    }

    # Cross-file reference ranking (lightweight dependency centrality).
    for f in files:
        ref_score = 0.0
        for other_rel, other_toks in file_tokens.items():
            if other_rel == f.rel_path:
                continue
            ref_score += float(len(f.identifiers & other_toks))
        # Slight boost for non-test source files with defined symbols.
        is_test = "test" in f.rel_path.lower()
        f.score = ref_score + (0.5 * len(f.symbols)) * (0.4 if is_test else 1.0)

    files.sort(key=lambda x: (-x.score, x.rel_path))

    lines: List[str] = [f"# RepoMap (budget={max_tokens} tokens, files_scanned={len(files)})"]
    used_tokens = estimate_tokens(lines[0])
    included_files = 0

    for f in files:
        if not f.symbols:
            continue
        block_lines = [f"\n{f.rel_path} (rank={f.score:.1f}):"] + [f"  {s}" for s in f.symbols[:20]]
        block = "\n".join(block_lines)
        cost = estimate_tokens(block)
        if used_tokens + cost > max_tokens and included_files > 0:
            break
        lines.append(block)
        used_tokens += cost
        included_files += 1

    output = "\n".join(lines) + "\n"
    stats = {
        "files_scanned": len(files),
        "files_included": included_files,
        "estimated_tokens": estimate_tokens(output),
        "max_tokens": max_tokens,
    }
    return (output, stats)


VAGUE_PHRASES = [
    "be thorough",
    "think step by step",
    "try your best",
    "be careful",
    "always remember to",
]


def lint_agents_md(path: Path) -> Dict[str, object]:
    if not path.exists():
        return {"ok": False, "file": str(path), "errors": ["File does not exist"], "warnings": []}

    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    tokens = estimate_tokens(text)
    errors: List[str] = []
    warnings: List[str] = []

    if len(lines) > 250:
        warnings.append(f"Bloat: {len(lines)} lines (>250). Move procedural details into on-demand skills or docs.")
    if tokens > 3000:
        warnings.append(f"High context tax: ~{tokens} tokens loaded every turn (>3000).")

    lower = text.lower()
    for phrase in VAGUE_PHRASES:
        if phrase in lower:
            warnings.append(f"Non-deterministic filler detected: '{phrase}'. Replace with a concrete check or hook.")

    has_verify = any(k in lower for k in ["pytest", "unittest", "npm test", "node --test", "cargo test", "go test", "critic_gate"])
    if not has_verify:
        warnings.append("No executable verification/test command mentioned. Give the agent a deterministic check to run.")

    return {
        "ok": len(errors) == 0,
        "file": str(path),
        "lines": len(lines),
        "estimated_tokens": tokens,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Token-budgeted RepoMap generator and AGENTS.md linter.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_map = sub.add_parser("repomap", help="Generate a token-budgeted symbol map of a repository.")
    p_map.add_argument("--root", default=".", help="Repository root")
    p_map.add_argument("--max-tokens", type=int, default=1000, help="Token budget (default 1000)")
    p_map.add_argument("--json", action="store_true", help="Emit JSON with map + stats")

    p_lint = sub.add_parser("lint-agents", help="Lint an AGENTS.md or CLAUDE.md file for context hygiene.")
    p_lint.add_argument("--file", default="AGENTS.md", help="Path to AGENTS.md / CLAUDE.md")
    p_lint.add_argument("--strict", action="store_true", help="Exit non-zero if any warnings are found")
    p_lint.add_argument("--json", action="store_true", help="Emit JSON report")

    args = parser.parse_args(argv)

    if args.cmd == "repomap":
        output, stats = build_repomap(Path(args.root).resolve(), max_tokens=args.max_tokens)
        if args.json:
            print(json.dumps({"ok": True, "stats": stats, "repomap": output}, indent=2))
        else:
            print(output, end="")
        return 0

    report = lint_agents_md(Path(args.file))
    if args.strict and report.get("warnings"):
        report["ok"] = False
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"File: {report['file']} | Lines: {report.get('lines', 0)} | Est. tokens: {report.get('estimated_tokens', 0)}")
        for err in report["errors"]:
            print(f"[ERROR] {err}")
        for warn in report["warnings"]:
            print(f"[WARN]  {warn}")
        if not report["errors"] and not report["warnings"]:
            print("[OK] AGENTS.md is lean and verification-backed.")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
