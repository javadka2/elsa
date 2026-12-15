"""Offline tests for shadow-only model routing. No provider/API calls."""
from contextlib import redirect_stdout
from io import StringIO

from config import CHAT_MODEL, EXPERT_MODEL, VISION_MODEL
from llm.model_router import choose_shadow_route, log_shadow_route


def main():
    simple = choose_shadow_route("سلام، خوبی؟", {"type": "message"})
    assert simple.task == "light_chat"
    assert simple.provider == "cloudflare_workers_ai"
    assert simple.model == "pending_access_and_benchmark"
    assert simple.active_provider == "groq" and simple.active_model == CHAT_MODEL

    complex_route = choose_shadow_route(
        "لطفاً معماری این پروژه را تحلیل کن و با گزینه دوم مقایسه کن.",
        {"type": "message"},
    )
    assert complex_route.task == "advanced_chat"
    assert complex_route.provider == "groq"
    assert complex_route.model == EXPERT_MODEL

    expert = choose_shadow_route("explain", {"type": "expert"})
    assert expert.task == "advanced_reasoning" and expert.model == EXPERT_MODEL

    app = choose_shadow_route("open app", {"type": "tool", "tool": "app_do"})
    assert app.task == "mac_app_agent" and app.model == CHAT_MODEL

    vision = choose_shadow_route("what is this?", {"type": "tool", "tool": "describe_image"})
    assert vision.task == "vision" and vision.model == VISION_MODEL

    web = choose_shadow_route("search this", {"type": "tool", "tool": "web_search"})
    assert web.task == "web_research" and web.model == "unchanged"

    specialist = choose_shadow_route("summarize this document", {"type": "tool", "tool": "ask_document"})
    assert specialist.provider == "existing_toolchain" and specialist.model == "unchanged"

    local = choose_shadow_route("go there", {"type": "navigate"})
    assert local.provider == "local" and local.model == "none"

    secret_prompt = "PRIVATE_PROMPT_MUST_NOT_BE_LOGGED"
    route = choose_shadow_route(secret_prompt, {"type": "message"})
    output = StringIO()
    with redirect_stdout(output):
        log_shadow_route(route, enabled=True)
    assert "model-router-shadow" in output.getvalue()
    assert secret_prompt not in output.getvalue()
    assert "pending_access_and_benchmark" in output.getvalue()

    disabled = StringIO()
    with redirect_stdout(disabled):
        log_shadow_route(route, enabled=False)
    assert disabled.getvalue() == ""

    print("Model router shadow tests passed.")


if __name__ == "__main__":
    main()
