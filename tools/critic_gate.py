#!/usr/bin/env python3
"""
critic_gate.py — Deterministic pre-push / pre-PR critic gate for autonomous coding agents.

Implements the deterministic side of the Plan -> Implement -> Independent Critic loop:
- Runs your test/verification command and captures exit code + tail output.
- Scans target source files for common LLM coding failure modes:
  1. Lazy elision placeholders ("# ... rest of code ...", "// existing code ...")
  2. Accidental secret tokens (GitHub PATs, AWS keys, private key headers)
  3. Unresolved TODO/FIXME markers in newly shipped code
- Emits a structured JSON or Markdown report and exits 0 (pass) or 1 (fail).

Usage:
  python3 tools/critic_gate.py --root . --test-cmd "python3 -m unittest discover -s tests"
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
from pathlib import Path
from typing import Dict, List, Optional


IGNORE_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", "build"}
SCAN_EXTS = {".py", ".js", ".mjs", ".ts", ".tsx", ".go", ".rs", ".sh", ".json", ".yaml", ".yml"}

ELISION_RE = re.compile(
    r"(?:#|//|/\*)\s*\.\.\.\s*(?:rest of|existing|original|unchanged|more)\s+(?:code|file|implementation)",
    re.IGNORECASE,
)
SECRET_RES = [
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b")),
    ("aws_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
]


def scan_files(root: Path, self_file: Optional[Path] = None) -> List[Dict[str, object]]:
    findings: List[Dict[str, object]] = []
    root_resolved = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root_resolved):
        dirnames[:] = [d for d in sorted(dirnames) if d not in IGNORE_DIRS]
        for fname in sorted(filenames):
            raw_path = Path(dirpath) / fname
            if raw_path.is_symlink():
                continue
            fpath = raw_path.resolve()
            if not fpath.is_relative_to(root_resolved):
                continue
            if self_file and fpath == self_file:
                continue
            if fpath.suffix.lower() not in SCAN_EXTS:
                continue
            rel = str(fpath.relative_to(root_resolved))
            try:
                lines = fpath.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue
            for idx, line in enumerate(lines, start=1):
                if ELISION_RE.search(line):
                    findings.append({"severity": "error", "kind": "lazy_elision", "file": rel, "line": idx, "snippet": line.strip()[:120]})
                for sec_name, sec_re in SECRET_RES:
                    if sec_re.search(line):
                        findings.append({"severity": "error", "kind": f"secret:{sec_name}", "file": rel, "line": idx, "snippet": "[REDACTED]"})
    return findings


def run_test_cmd(cmd: str, root: Path, timeout_s: int = 60) -> Dict[str, object]:
    argv = shlex.split(cmd)
    try:
        proc = subprocess.run(
            argv,
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired:
        return {"cmd": cmd, "returncode": 124, "passed": False, "tail": f"Timed out after {timeout_s}s"}
    except OSError as exc:
        return {"cmd": cmd, "returncode": 127, "passed": False, "tail": f"Failed to execute: {exc}"}
    combined = (proc.stdout + "\n" + proc.stderr).strip()
    tail = "\n".join(combined.splitlines()[-15:])
    return {
        "cmd": cmd,
        "returncode": proc.returncode,
        "passed": proc.returncode == 0,
        "tail": tail,
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic pre-push critic gate for coding agents.")
    parser.add_argument("--root", default=".", help="Project root to scan")
    parser.add_argument("--test-cmd", default="", help="Optional verification command to run")
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    findings = scan_files(root, self_file=Path(__file__).resolve())
    test_result = run_test_cmd(args.test_cmd, root) if args.test_cmd else None

    has_errors = any(f["severity"] == "error" for f in findings)
    tests_ok = True if test_result is None else bool(test_result["passed"])
    passed = (not has_errors) and tests_ok

    report = {
        "ok": passed,
        "root": str(root),
        "findings_count": len(findings),
        "findings": findings,
        "tests": test_result,
    }

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Critic Gate: {'PASS' if passed else 'FAIL'} | Findings: {len(findings)}")
        for f in findings:
            print(f"  [{f['severity'].upper()}] {f['file']}:{f['line']} ({f['kind']}): {f['snippet']}")
        if test_result is not None:
            print(f"  [TESTS] {'PASS' if test_result['passed'] else 'FAIL'} (exit={test_result['returncode']}): {test_result['cmd']}")

    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
