"""Run ELSA regression scripts in isolated Python processes.

Use `python run_tests.py` from the ELSA directory. The older offline test files
install lightweight modules in sys.modules, so each is intentionally launched
in its own process instead of being collected together by pytest.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TESTS = (
    "test_identity.py",
    "test_bridge.py",
    "test_tools_v33.py",
    "test_engine_v33.py",
    "test_groq_provider.py",
    "test_cloudflare_benchmark.py",
    "test_groq_invalid_json.py",
    "test_groq_resilience.py",
    "test_rate_budget.py",
    "test_printed_tool_recovery.py",
    "test_app_catalog.py",
    "test_app_routing.py",
    "test_app_agent.py",
    "test_app_control.py",
    "test_chat_session_regressions.py",
    "test_search_files_names.py",
    "test_nl_query_fixes.py",
    "test_open_show_behavior.py",
    "test_deep_search_planner.py",
    "test_search_hybrid.py",
    "network/test_ss_uri.py",
    "network/test_keychain.py",
    "network/test_xray_config.py",
    "network/test_manager.py",
    "test_stage271_files.py",
    "test_live_routing_regressions.py",
    "test_hybrid_features.py",
    "conversation/test_router_patterns.py",
    "conversation/test_router_followups.py",
    "conversation/test_router_intent.py",
    "conversation/test_language.py",
    "test_stability_fixes.py",
    "test_search_index_engine.py",
    "test_search_bench.py",
    "test_file_listing_pages.py",
    "test_app_runtime.py",
    "test_media_discovery.py",
    "test_universal_gui.py",
    "test_visual_control.py",
    "test_multi_app_workflow.py",
    "test_install_intelligence.py",
    "test_task_verification.py",
    "test_pdf_ocr.py",
    "test_conversation_reliability.py",
    "test_emotion_background.py",
    "test_multi_provider.py",
    "test_ram_and_keepalive.py",
    "test_stt_route.py",
    "test_ui_audio_js.py",
)


def main() -> int:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT)
    failures = []
    for test in TESTS:
        print(f"\n===== {test} =====", flush=True)
        result = subprocess.run(
            [sys.executable, test],
            cwd=ROOT,
            env=environment,
            check=False,
        )
        if result.returncode:
            failures.append((test, result.returncode))
            print(f"FAILED: {test} (exit {result.returncode})", flush=True)
        else:
            print(f"PASSED: {test}", flush=True)

    print()
    if failures:
        print(f"{len(failures)} test script(s) failed:", flush=True)
        for test, code in failures:
            print(f" - {test}: exit {code}", flush=True)
        return 1
    print(f"All {len(TESTS)} test scripts passed.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
