"""Bounded package-manager installation and read-only terminal diagnostics.

Use official Homebrew core/cask metadata, not generated shell scripts. No
bootstrap, sudo, arbitrary taps, downloaded shell code, or password handling.
An install plan is bound to the exact package metadata and signed approval.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import signal
import subprocess
import tempfile
from pathlib import Path

from tools.mac import app_catalog, workflow

PACKAGE_RE = re.compile(r"[a-z0-9][a-z0-9+@._-]{0,99}\Z")
BREW_PATHS = ("/opt/homebrew/bin/brew", "/usr/local/bin/brew")
STORE_BUNDLE = "com.apple.AppStore"
PROBES = {
    "macos": ["/usr/bin/sw_vers"],
    "architecture": ["/usr/bin/uname", "-m"],
    "disk": ["/bin/df", "-h", "/"],
    "developer_tools": ["/usr/bin/xcode-select", "-p"],
    "git": ["/usr/bin/git", "--version"],
}
MAX_OUTPUT = 128 * 1024


def valid_package(kind, token):
    return kind in ("cask", "formula") and isinstance(token, str) and PACKAGE_RE.fullmatch(token) is not None


def brew_path():
    for path in BREW_PATHS:
        if Path(path).is_file() and os.access(path, os.X_OK):
            return path
    raise RuntimeError("Homebrew not found in standard installation paths; install it manually from brew.sh if desired")


def _run(argv, timeout):
    # No shell expansion, stdin, inherited API tokens, or interactive escalation.
    # Keep Homebrew's standard user environment, not ELSA's .env secrets.
    env = {"HOME": str(Path.home()), "PATH": "/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/local/sbin:/usr/bin:/bin:/usr/sbin:/sbin",
           "LANG": "en_US.UTF-8", "HOMEBREW_NO_AUTO_UPDATE": "1",
           "HOMEBREW_NO_ANALYTICS": "1", "HOMEBREW_NO_ENV_HINTS": "1",
           "NONINTERACTIVE": "1", "GIT_TERMINAL_PROMPT": "0"}
    # A private temporary file bounds memory usage while retaining the last
    # diagnostic output. A timeout ends the process group; never retry install.
    with tempfile.TemporaryFile() as output:
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=output,
                             stderr=subprocess.STDOUT, env=env, cwd=str(Path.home()),
                             start_new_session=True, shell=False)
        try:
            code = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait()
            raise RuntimeError("Command timed out; partial changes may remain. Inspect installation before retrying.")
        end = output.tell()
        output.seek(max(0, end - MAX_OUTPUT))
        text = output.read(MAX_OUTPUT).decode("utf-8", "replace")
    return code, text


def _metadata(data, kind, token):
    rows = data.get("casks" if kind == "cask" else "formulae") if isinstance(data, dict) else None
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise ValueError("Package identity is not unique")
    row = rows[0]
    name = row.get("token" if kind == "cask" else "name")
    tap = row.get("tap")
    if name != token or tap != ("homebrew/cask" if kind == "cask" else "homebrew/core"):
        raise ValueError("Only exact packages from official Homebrew core/cask are supported")
    if row.get("disabled") or row.get("deprecated"):
        raise ValueError("Package is disabled or deprecated")
    version = row.get("version") if kind == "cask" else (row.get("versions") or {}).get("stable")
    if not isinstance(version, str) or not version:
        raise ValueError("Package version unavailable")
    artifacts = []
    if kind == "cask":
        for artifact in row.get("artifacts") or []:
            if not isinstance(artifact, dict):
                continue
            for value in artifact.get("app", []):
                if isinstance(value, str) and value.endswith(".app"):
                    artifacts.append(Path(value).name)
                elif isinstance(value, dict) and isinstance(value.get("target"), str) and value["target"].endswith(".app"):
                    artifacts.append(Path(value["target"]).name)
    return {"kind":kind,"token":token,"tap":tap,"version":version,
            "homepage":str(row.get("homepage") or "")[:500],
            "url":str(row.get("url") or "")[:1000] if kind == "cask" else "",
            "sha256":str(row.get("sha256") or "") if kind == "cask" else "",
            "artifacts":artifacts,"installed":bool(row.get("installed"))}


class InstallBackend:
    def info(self, kind, token):
        if not valid_package(kind, token):
            raise ValueError("Invalid package token or type")
        brew = brew_path()
        code, output = _run([brew, "info", "--json=v2", "--" + kind, token], 45)
        if code:
            raise RuntimeError("Homebrew package lookup failed: " + output[-500:])
        # Info output must be JSON; fail rather than guess identity.
        plan = _metadata(json.loads(output), kind, token)
        plan["brew"] = brew
        plan["argv"] = [brew, "install", "--" + kind, token]
        return plan

    def install(self, approved):
        fresh = self.info(approved["kind"], approved["token"])
        if fresh != approved:
            if fresh["installed"] and all(fresh.get(k) == approved.get(k) for k in ("kind","token","tap")):
                return {"status":"already_installed", "package":fresh, "apps":[]}
            raise RuntimeError("Package metadata changed; a new approval is required")
        if approved["installed"]:
            return {"status":"already_installed", "package":approved, "apps":[]}
        code, output = _run(approved["argv"], 600)
        # Read package state even on a nonzero exit; do not retry an uncertain installation.
        observed = self.info(approved["kind"], approved["token"])
        apps = []
        if approved["kind"] == "cask":
            catalog = app_catalog.load_catalog(rescan=True)
            names = set(approved["artifacts"])
            apps = [{"name":a["name"],"bundle_id":a["bundle_id"],"path":a["path"]}
                    for a in catalog if Path(a["path"]).name in names and Path(a["path"]).is_dir()]
        status = "installed" if code == 0 and observed["installed"] else "unverified"
        return {"status":status,"exit_code":code,"package":observed,"apps":apps,
                "diagnostic":output[-1200:] if status != "installed" else ""}

    def probe(self, name):
        if name == "homebrew":
            argv = [brew_path(), "--version"]
        elif name in PROBES:
            argv = PROBES[name]
        else:
            raise ValueError("Unknown read-only diagnostic")
        code, output = _run(argv, 15)
        return {"probe":name,"exit_code":code,"output":output[-1200:]}

    def check_app(self, name):
        catalog = app_catalog.load_catalog(rescan=True)
        app = workflow.exact_app(name, catalog)
        if not app or not Path(app["path"]).is_dir():
            return {"query":name,"status":"not_verified"}
        return {"query":name,"status":"installed","name":app["name"],
                "bundle_id":app["bundle_id"],"version":app.get("version",""),"path":app["path"]}


def prior_plan(step, trace):
    n = step.get("source_step")
    if type(n) is not int or not 1 <= n <= len(trace):
        raise ValueError("Installation requires an earlier package_info observation")
    record = trace[n-1]
    plan = record.get("install_plan")
    if (record.get("status") != "observed" or record.get("step",{}).get("action") != "package_info"
            or not isinstance(plan,dict) or plan.get("token") != step.get("token")
            or plan.get("kind") != step.get("kind")):
        raise ValueError("Package identity does not match the observed install plan")
    return plan


def confirmation(plan, language):
    command = shlex.join(plan["argv"])
    detail = f"{plan['tap']}/{plan['token']} | {plan['version']}\n{plan['homepage']}\n{command}"
    if language == "fa":
        return "نصب این پکیج ممکن است فایل‌ها و وابستگی‌های سیستم را تغییر دهد. منبع و فرمان:\n" + detail + "\nبرای اجرا «تأیید» یا «لغو» بگو."
    return "Installing this package may change files and dependencies. Source and command:\n" + detail + "\nSay confirm or cancel."
