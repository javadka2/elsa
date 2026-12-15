"""Isolated App Intelligence + Groq regression suite.

No live Mac or Groq operations are intended. Copy tracked source/test fixtures
only into a temporary directory, omit the real .env/data, provide a temporary
HOME, and reject Python subprocess and outbound socket calls in each test.
These are guardrails for trusted regression scripts, not a security sandbox.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TESTS = (
    "test_app_catalog.py", "test_app_runtime.py", "test_app_routing.py",
    "test_app_control.py", "test_app_agent.py", "test_media_discovery.py",
    "test_universal_gui.py", "test_visual_control.py", "test_multi_app_workflow.py",
    "test_install_intelligence.py", "test_task_verification.py",
    "test_groq_provider.py", "test_groq_invalid_json.py", "test_groq_resilience.py",
    "test_rate_budget.py", "test_conversation_reliability.py",
    "test_live_app_regressions.py", "test_web_search.py", "test_safari_browser.py", "test_identity.py",
    "test_model_router.py", "test_engine_v33.py",
)
BOOTSTRAP = '''
import runpy, sys
from pathlib import Path
def guard(event, args):
    if event in {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn",
                 "socket.connect", "socket.getaddrinfo"}:
        raise RuntimeError("OFFLINE ACCEPTANCE: blocked " + event)
sys.addaudithook(guard)
script = Path(sys.argv[1]).resolve()
sys.argv = [str(script), *sys.argv[2:]]
runpy.run_path(str(script), run_name="__main__")
'''


def snapshot(destination):
    # git ls-files is relative to the ELSA subdirectory. Do not copy .env,
    # databases, media or arbitrary untracked files from the user's Mac.
    raw = subprocess.check_output(["git", "ls-files", "-z", "--", "*.py", "*.jsonl"], cwd=ROOT)
    paths = [Path(os.fsdecode(p)) for p in raw.split(b"\0") if p]
    copied = []
    for relative in paths:
        source = ROOT / relative
        if not source.is_file() or source.is_symlink() or not source.resolve().is_relative_to(ROOT):
            continue
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        copied.append(target)
    # The new worker lives beside ELSA, not inside it. Copy only its tracked
    # Python sources into the sibling package of the isolated snapshot.
    repo = ROOT.parent
    web_files = subprocess.check_output(["git", "ls-files", "-z", "--", "web_search/*.py"], cwd=repo)
    for name in web_files.split(b"\0"):
        if not name:
            continue
        relative = Path(os.fsdecode(name))
        source = repo / relative
        if not source.is_file() or source.is_symlink() or not source.resolve().is_relative_to(repo / "web_search"):
            continue
        target = destination.parent / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        copied.append(target)

    # Emotion is also a sibling package imported by the conversation engine.
    # Include only tracked Python sources in the isolated snapshot; never copy
    # local state, credentials, or arbitrary untracked files.
    emotion_root = repo / "emotion"
    if (emotion_root / "__init__.py").is_file():
        emotion_files = subprocess.check_output(["git", "ls-files", "-z", "--", "emotion"], cwd=repo)
        for name in emotion_files.split(b"\0"):
            if not name:
                continue
            relative = Path(os.fsdecode(name))
            if relative.suffix != ".py":
                continue
            source = repo / relative
            if not source.is_file() or source.is_symlink() or not source.resolve().is_relative_to(emotion_root):
                continue
            target = destination.parent / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            copied.append(target)
        if not (destination.parent / "emotion" / "__init__.py").is_file():
            raise RuntimeError("isolated snapshot is missing the tracked Emotion package")
    return copied


def isolated_environment(home, source):
    # The existing virtualenv interpreter supplies dependencies. No real API
    # credentials or local configuration are inherited into the children.
    home.mkdir()
    for name in ("Desktop", "Downloads", "Documents", "Library"):
        (home / name).mkdir()
    return {"HOME": str(home), "PATH": os.defpath, "PYTHONPATH": str(source),
            "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
            "TMPDIR": str(home), "GROQ_ALLOW_IMAGE_UPLOAD": "0",
            "GROQ_API_KEY": "offline-test-not-a-real-key"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--report", type=Path, help="Optional JSON status report (no test output or credentials)")
    parser.add_argument("--timeout", type=int, default=120, help="Per-script timeout in seconds")
    args = parser.parse_args()
    if args.list:
        print("\n".join(TESTS + ("eval/run_model_comparison.py --check",)))
        return 0
    if not 10 <= args.timeout <= 600:
        parser.error("--timeout must be between 10 and 600 seconds")
    rows = []
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    with tempfile.TemporaryDirectory(prefix="elsa-app-acceptance-") as tmp:
        base = Path(tmp)
        source = base / "source"
        source.mkdir()
        copied = snapshot(source)
        syntax_errors = []
        for path in copied:
            if path.suffix == ".py":
                try:
                    compile(path.read_bytes(), str(path.relative_to(base)), "exec")
                except (SyntaxError, ValueError) as error:
                    syntax_errors.append(f"{path.relative_to(base)}:{getattr(error, 'lineno', '?')}: {error.msg if isinstance(error, SyntaxError) else type(error).__name__}")
        for error in syntax_errors:
            print("SYNTAX ERROR:", error, flush=True)
        rows.append({"test": "tracked Python syntax", "status": "failed" if syntax_errors else "passed",
                     "files": sum(p.suffix == ".py" for p in copied), "errors": syntax_errors})
        commands = [(name, []) for name in TESTS] + [("eval/run_model_comparison.py", ["--check"])]
        for index, (name, flags) in enumerate(commands):
            label = " ".join([name, *flags])
            print(f"\n===== {label} =====", flush=True)
            started = time.monotonic()
            env = isolated_environment(base / f"home-{index}", source)
            status = "failed"
            code = None
            try:
                # A missing entry point or optimized-away assertions must not
                # be recorded as a successful test.
                script = source / name
                if not script.is_file():
                    raise FileNotFoundError(name)
                text = script.read_text(encoding="utf-8")
                if "__main__" not in text or "assert " not in text:
                    raise RuntimeError("Test entry point/assertions missing")
                result = subprocess.run([sys.executable, "-B", "-c", BOOTSTRAP, str(script), *flags],
                                        cwd=source, env=env, timeout=args.timeout, check=False)
                code = result.returncode
                status = "passed" if code == 0 else "failed"
            except subprocess.TimeoutExpired:
                status = "timeout"
            except (OSError, RuntimeError) as error:
                print(str(error), flush=True)
            rows.append({"test": label, "status": status, "exit_code": code,
                         "seconds": round(time.monotonic()-started, 2)})
            print(status.upper() + ": " + label, flush=True)
    passed = sum(row["status"] == "passed" for row in rows)
    print(f"\nOffline checks: {passed}/{len(rows)} passed. Real Mac/API acceptance NOT run.", flush=True)
    if args.report:
        args.report.expanduser().write_text(json.dumps({"revision":revision,"scope":"offline working tree snapshot","checks":rows}, indent=2), encoding="utf-8")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
