"""Evidence contracts for the app agent. No LLM is used to validate provenance.

Matching a quotation to observed data is NOT proof that the model's semantic
interpretation is correct. Keep that distinction in the result and audit log.
"""
from __future__ import annotations

import json
import re

MUTATIONS = {"script", "menu", "press", "type", "key", "focus", "scroll",
             "activate", "open_url", "open_document", "package_install",
             "mouse_click", "mouse_scroll", "mouse_drag"}
# A deliberately narrow read-shaped AppleScript is still only app-reported
# evidence, not a sandbox or independently verified fact.
READ_SCRIPT = re.compile(r'^tell application (?:id )?"[^"\r\n]+" to get [^\r\n;]+$', re.I)
READ_ACTIONS = {"read", "read_menu", "look", "find_apps", "terminal_probe",
                "package_info", "installation_check", "verify_file"}


def mutation(step):
    kind = step.get("action")
    if kind == "script" and READ_SCRIPT.fullmatch(str(step.get("script", "")).strip()):
        return False
    return kind in MUTATIONS


def evidence_text(record):
    if record.get("status") != "observed":
        return ""
    kind = record.get("step", {}).get("action")
    text = str(record.get("observation", "")).strip()
    if not text or "READBACK UNAVAILABLE:" in text or text.startswith(("ERROR:", "REFUSED:", "(no readable controls", "(the script ran")):
        return ""
    if kind == "activate":
        return text if text.endswith("(verified)") else ""
    if kind in READ_ACTIONS or kind == "package_install":
        if kind == "read" and "FRONT WINDOW:" not in text and "NO WINDOW" not in text:
            return ""
        if kind == "read_menu" and not text.strip():
            return ""
        if kind == "look" and not record.get("visual_frame"):
            return ""
        return text
    if kind == "script":
        return text if not mutation(record["step"]) else ""
    # A click, key or document-open dispatch is not proof by itself. Only
    # actual readback content is eligible for the model's quoted evidence.
    marker = "\nAFTER ACTION (task outcome still needs verification):\n"
    if marker in text:
        after = text.split(marker, 1)[1].strip()
        if "FRONT WINDOW:" in after or "NO WINDOW" in after:
            return after
    return ""


def validate_completion(step, trace):
    refs = step.get("evidence")
    if not isinstance(refs, list) or not refs or len(refs) > 12:
        return False, "done requires evidence references with step and exact quote"
    cited = []
    for ref in refs:
        if not isinstance(ref, dict):
            return False, "invalid evidence reference"
        n, quote = ref.get("step"), ref.get("quote")
        if type(n) is not int or not 1 <= n <= len(trace):
            return False, "evidence step does not exist"
        if not isinstance(quote, str) or not 1 <= len(quote.strip()) <= 400:
            return False, "evidence needs an exact nonempty quote"
        row = trace[n-1]
        if quote.strip() not in evidence_text(row) or not evidence_text(row):
            return False, "quote not present in eligible observation"
        cited.append((n, row))
    # For every touched app require a cited observation at or after its
    # latest mutation, not evidence from another app or an earlier state.
    latest = {}
    for i, row in enumerate(trace, 1):
        if row.get("status") == "observed" and mutation(row.get("step", {})):
            latest[row.get("bundle")] = i
    for bundle, n in latest.items():
        if not any(i >= n and r.get("bundle") == bundle for i, r in cited):
            return False, "missing post-action observation for " + str(bundle)
    return True, ""


def verify_file(step, request, trace):
    from tools.mac.workflow import handoff_source
    # Reuse the local regular-file provenance checks; no file content read.
    fact = handoff_source(step, request, trace)
    return {"fact":"file_exists", **fact}


def recovery_text(trace, language):
    observed = sum(row.get("status") == "observed" for row in trace)
    if language == "fa":
        return f"تا اینجا {len(trace)} مرحله ثبت شده ({observed} مشاهده). نتیجه کامل تأیید نشده. برای فقط بررسی وضعیت فعلی، «تأیید» بگو؛ هیچ فرمان قبلی دوباره اجرا نمی‌شود."
    return f"{len(trace)} steps recorded ({observed} observations). Completion is unverified. Say confirm to inspect current state only; no previous command will be replayed."


def recovery_summary(trace, fact, language):
    heading = "بررسی بعد از توقف (بدون تکرار عملیات):" if language == "fa" else "Inspection after interruption (no action replayed):"
    caveat = "نتیجهٔ کل درخواست هنوز تأیید نشده." if language == "fa" else "The overall task outcome remains unverified."
    return heading + "\n" + str(fact)[:1600] + "\n" + caveat
