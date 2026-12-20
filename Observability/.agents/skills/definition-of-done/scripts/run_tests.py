"""Run all automated suites for this workspace; no live evaluation commands."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter


WORKSPACE_ROOT = Path(__file__).resolve().parents[4]
SUITES = (
    ("workflow", "Workflow and guardrails", ".", "langGraph_PoC/tests"),
    ("dataset", "Golden dataset", ".", "langGraph_PoC/evaluation/tests"),
    ("api", "FastAPI, metrics and tracing", "langGraph_PoC/langGraph FastAPI", "tests"),
    ("ui", "Streamlit UI", "Langchain_steamlit", "tests"),
    ("injection", "Injection runner", ".", "AI_Safety/tests"),
    ("privacy", "Privacy runner", ".", "AI_Safety/pii_sensitive/tests"),
)


def interpreter(override: str | None) -> str:
    if override:
        candidate = Path(override).expanduser()
        resolved = str(candidate.resolve()) if candidate.is_file() else shutil.which(override)
        if not resolved:
            raise ValueError("The requested Python interpreter was not found.")
        return resolved
    for environment in (WORKSPACE_ROOT / "langGraph_PoC" / ".venv", WORKSPACE_ROOT / ".venv"):
        candidate = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def run_suite(suite: tuple, python: str, log_dir: Path, timeout: int) -> dict:
    key, label, relative_cwd, start = suite
    cwd = WORKSPACE_ROOT / relative_cwd
    log = log_dir / f"{key}.log"
    command = [python, "-m", "unittest", "discover", "-s", start, "-v"]
    result = {"suite": label, "command": command, "cwd": str(cwd), "log": str(log),
              "tests_run": 0, "failures": 0, "errors": 0, "skipped": 0, "status": "error"}
    started = perf_counter()
    if not (cwd / start).is_dir():
        result["reason"] = "Required test directory is missing."
        log.write_text(result["reason"] + "\n", encoding="utf-8")
        return result
    try:
        with log.open("w", encoding="utf-8") as output:
            process = subprocess.run(command, cwd=cwd, stdout=output, stderr=subprocess.STDOUT,
                                     env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=timeout, check=False)
        result["exit_code"] = process.returncode
        text = log.read_text(encoding="utf-8", errors="replace")
        counts = re.findall(r"^Ran (\d+) tests? in .+$", text, flags=re.MULTILINE)
        if counts:
            result["tests_run"] = int(counts[-1])
        endings = re.findall(r"^(?:OK|FAILED)(?: \(([^\n]*)\))?\s*$", text, flags=re.MULTILINE)
        for field in ("failures", "errors", "skipped"):
            match = re.search(rf"\b{field}=(\d+)\b", endings[-1] if endings else "")
            result[field] = int(match[1]) if match else 0
        if process.returncode != 0:
            result.update(status="failed", reason="unittest returned a nonzero exit code; inspect the log.")
        elif not counts or not endings or result["tests_run"] == 0:
            result["reason"] = "No nonempty unittest result was found; discovery cannot count as a pass."
        elif result["failures"] or result["errors"]:
            result.update(status="failed", reason="The unittest summary reports failures or errors.")
        else:
            result["status"] = "passed"
    except subprocess.TimeoutExpired:
        result.update(status="timeout", reason=f"Suite exceeded {timeout} seconds.")
    except OSError as error:
        result["reason"] = f"Could not launch the suite: {error}"
    result["duration_seconds"] = round(perf_counter() - started, 3)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", help="Override the shared virtual-environment interpreter.")
    parser.add_argument("--jobs", type=int, choices=range(1, len(SUITES) + 1), default=2)
    parser.add_argument("--timeout", type=int, default=300, help="Maximum seconds per suite (default: 300).")
    parser.add_argument("--list", action="store_true", help="Show test commands without running them.")
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if not (WORKSPACE_ROOT / "AGENTS.md").is_file():
        parser.error("The skill must remain inside this workspace's .agents/skills directory.")
    try:
        python = interpreter(args.python)
    except ValueError as error:
        parser.error(str(error))
    if args.list:
        for _, label, cwd, start in SUITES:
            print(f"{label}: cwd={WORKSPACE_ROOT / cwd}")
            print(subprocess.list2cmdline([python, "-m", "unittest", "discover", "-s", start, "-v"]))
        return 0

    log_dir = Path(tempfile.mkdtemp(prefix="definition-of-done-"))
    print(f"Python: {python}", flush=True)
    print(f"Logs: {log_dir}", flush=True)
    results = []
    with ThreadPoolExecutor(max_workers=args.jobs) as executor:
        pending = {executor.submit(run_suite, suite, python, log_dir, args.timeout): suite[1] for suite in SUITES}
        for future in as_completed(pending):
            result = future.result()
            results.append(result)
            print(f"{result['status'].upper()}: {result['suite']} ({result['tests_run']} tests)", flush=True)
            if result["status"] != "passed":
                print(f"  {result['reason']} Log: {result['log']}", flush=True)
    order = {suite[1]: index for index, suite in enumerate(SUITES)}
    results.sort(key=lambda result: order[result["suite"]])
    totals = {field: sum(result[field] for result in results) for field in ("tests_run", "failures", "errors", "skipped")}
    passed = all(result["status"] == "passed" for result in results)
    summary = {"workspace": str(WORKSPACE_ROOT), "python": python, "passed": passed,
               "totals": totals, "suites": results}
    (log_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"Tests run: {totals['tests_run']}; failures: {totals['failures']}; "
          f"errors: {totals['errors']}; skipped: {totals['skipped']}.", flush=True)
    print(f"Definition of done: {'PASS' if passed else 'FAIL'}. Summary: {log_dir / 'summary.json'}", flush=True)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
