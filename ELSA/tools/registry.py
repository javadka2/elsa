import inspect


class ToolExecutionError(RuntimeError):
    """A tool was invoked but failed; the caller can report failure explicitly."""


from search.service import (
    build_search_index,
    count_directory_items,
    find_projects,
    get_file_info,
    largest_files,
    list_directory_page as list_directory,
    path_exists,
    preview_file,
    recent_files,
    search_contents,
    search_files,
    semantic_search,
)
from tools.automation_tools import (
    create_recurring_reminder,
    daily_brief,
    delete_recurring_reminder,
    list_recurring_reminders,
    organize_folder,
    search_history,
    set_timer,
)
from tools.knowledge_tools import ask_document, ask_files
from tools.file_query_tools import (
    analyze_project, ask_computer, deep_search, describe_folder, pick_random, query_files,
)
from tools.capabilities import list_capabilities
from tools.permissions import PERMISSIONS, check_permissions
from tools.recovery import classify_error, permission_key, recover_arguments, similar_paths
from tools.result import ToolResult, as_result
from tools.specs import READ, SENSITIVE, SPEC_BY_NAME
from conversation.working_memory import working_memory
from tools.mac.apple_reminders import apple_reminders_action
from tools.mac.app_agent import app_do
from tools.mac.app_catalog import app_catalog
from tools.mac.apps import app_action
from tools.mac.calendar import calendar_action
from tools.mac.audio import audio_control
from tools.mac.clipboard import clipboard_action
from tools.mac.display import display_control
from tools.mac.files import file_action
from tools.mac.media import media_control
from tools.mac.power import power_control
from tools.mac.notes import notes_action
from tools.mac.screenshots import take_screenshot
from tools.mac.shortcuts import shortcuts_action
from tools.mac.system_info import system_info
from tools.mac.system_profile import list_installed_apps, system_profile
from tools.memory_tools import save_memory_tool
from tools.reminder_tools import create_reminder
from tools.vision import describe_image, describe_screen
from tools.weather_tool import get_weather
from tools.web_tools import web_search, web_link_action, hybrid_search
from tools.system_tools import (
    create_file,
    create_folder,
    open_app,
    write_file,
)


TOOLS = {
    # Existing stable tools
    "create_folder": create_folder,
    "create_file": create_file,
    "write_file": write_file,
    "open_app": open_app,
    "save_memory": save_memory_tool,
    "create_reminder": create_reminder,

    # Deep Search / Deep Search v2
    "search_files": search_files,
    "search_contents": search_contents,
    "semantic_search": semantic_search,
    "build_search_index": build_search_index,
    "preview_file": preview_file,
    "get_file_info": get_file_info,
    "recent_files": recent_files,
    "largest_files": largest_files,
    "list_directory": list_directory,
    "count_directory_items": count_directory_items,
    "path_exists": path_exists,
    "ask_computer": ask_computer,
    "query_files": query_files,
    "pick_random": pick_random,
    "deep_search": deep_search,
    "describe_folder": describe_folder,
    "analyze_project": analyze_project,
    "find_projects": find_projects,

    # Advanced macOS tools
    "file_action": file_action,
    "app_action": app_action,
    "audio_control": audio_control,
    "display_control": display_control,
    "clipboard_action": clipboard_action,
    "take_screenshot": take_screenshot,
    "media_control": media_control,
    "system_info": system_info,
    "power_control": power_control,

    # Knowledge: this Mac, the screen, the user's files, past conversations
    "system_profile": system_profile,
    "list_installed_apps": list_installed_apps,
    "app_catalog": app_catalog,
    "app_do": app_do,
    "describe_screen": describe_screen,
    "describe_image": describe_image,
    "ask_files": ask_files,
    "ask_document": ask_document,
    "search_history": search_history,
    "list_capabilities": list_capabilities,
    "check_permissions": check_permissions,

    # Mac apps and the web-free weather service
    "calendar_action": calendar_action,
    "notes_action": notes_action,
    "apple_reminders_action": apple_reminders_action,
    "shortcuts_action": shortcuts_action,
    "get_weather": get_weather,
    "web_search": web_search,
    "web_link_action": web_link_action,
    "hybrid_search": hybrid_search,

    # Time and automation
    "set_timer": set_timer,
    "create_recurring_reminder": create_recurring_reminder,
    "list_recurring_reminders": list_recurring_reminders,
    "delete_recurring_reminder": delete_recurring_reminder,
    "organize_folder": organize_folder,
    "daily_brief": daily_brief,
}


FILE_RESULT_TOOLS = {
    "search_files", "search_contents", "semantic_search", "list_directory",
    "path_exists", "count_directory_items", "recent_files", "largest_files",
    "find_projects", "ask_computer", "query_files", "deep_search", "pick_random",
    "hybrid_search",
}


def _remember_result_items(tool_name: str, arguments: dict, result: ToolResult) -> None:
    """Feed verified file paths into short-lived working memory for follow-ups."""
    items = result.items
    if not items and "items" not in result.data and tool_name in FILE_RESULT_TOOLS:
        try:
            from search.service import get_last_result_paths
            from search import taxonomy
            from datetime import datetime
            from pathlib import Path

            items = []
            for raw in get_last_result_paths():
                path = Path(raw)
                try:
                    if not path.exists():
                        continue
                    stat = path.stat()
                    is_dir = path.is_dir()
                    items.append({
                        "path": str(path.resolve()),
                        "name": path.name,
                        "folder": str(path.parent.resolve()),
                        "kind": "folder" if is_dir else taxonomy.kind_of(path),
                        "size": 0 if is_dir else stat.st_size,
                        "mtime": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                    })
                except OSError:
                    continue
        except Exception:
            items = []

    if items:
        working_memory.remember_items(
            items[:200],
            source=tool_name,
            search={"tool": tool_name, "arguments": {
                key: value for key, value in (arguments or {}).items()
                if key in {"root", "path", "location", "types", "sort", "limit"}
            }},
        )
    elif tool_name in FILE_RESULT_TOOLS:
        working_memory.clear()


def _settings_url(code: str | None) -> str | None:
    return PERMISSIONS.get(code, {}).get("url") if code else None


async def execute_tool(
    tool_name: str,
    arguments: dict,
    language: str = "fa",
    *,
    raise_errors: bool = False,
    structured: bool = False,
):
    """Execute only registered tools; optionally return structured data for the HUD.

    Legacy callers still receive strings. The ELSA engine requests structured
    results so file cards, working memory and permission notices use verified
    tool output rather than parsing assistant prose.
    """
    tool = TOOLS.get(tool_name)
    if tool is None:
        text = (
            f"Tool '{tool_name}' doesn't exist."
            if language == "en"
            else f"ابزار '{tool_name}' وجود نداره."
        )
        result = ToolResult(text=text, ok=False, error="invalid")
        if structured:
            return result
        if raise_errors:
            raise ToolExecutionError(text)
        return text

    call_arguments = dict(arguments or {})
    call_arguments["language"] = language
    spec = SPEC_BY_NAME.get(tool_name)

    async def invoke(args: dict) -> ToolResult:
        value = tool(**{**args, "language": language})
        if inspect.isawaitable(value):
            value = await value
        return as_result(value)

    try:
        result = await invoke(call_arguments)
        if result.ok:
            _remember_result_items(tool_name, call_arguments, result)
        elif tool_name in FILE_RESULT_TOOLS:
            working_memory.clear()
        if structured:
            return result
        if not result.ok and raise_errors:
            raise ToolExecutionError(result.text)
        return result.text

    except ToolExecutionError:
        raise
    except Exception as error:
        code, message = classify_error(error, language)

        # A single close-path retry is allowed only for tools explicitly marked
        # read-only or sensitive in the central capability catalog.
        if code == "path" and spec is not None and spec.safety in {READ, SENSITIVE}:
            fixed = recover_arguments(call_arguments)
            if fixed is not None:
                new_arguments, corrected = fixed
                try:
                    retried = await invoke(new_arguments)
                    if retried.ok:
                        note = (
                            f"(I corrected the path to {corrected})\\n"
                            if language == "en"
                            else f"(مسیر رو به {corrected} اصلاح کردم)\\n"
                        )
                        retried.text = note + retried.text
                        _remember_result_items(tool_name, new_arguments, retried)
                        if structured:
                            return retried
                        return retried.text
                    result = retried
                    code, message = retried.error or code, retried.text
                except Exception as retry_error:
                    error = retry_error
                    code, message = classify_error(retry_error, language)

        hint = message if code in {"permission", "automation"} else None
        data = {}
        key = permission_key(error)
        if key:
            data["settings_url"] = _settings_url(key)
        if code == "path":
            missing = next(
                (call_arguments[k] for k in ("path", "source") if isinstance(call_arguments.get(k), str)),
                "",
            )
            close = similar_paths(missing) if missing else []
            if close:
                message += ("\\nDid you mean: " if language == "en" else "\\nشاید منظورت اینه: ") + "، ".join(close)

        failed = ToolResult(text=message, ok=False, error=code, hint=hint, data=data)
        if tool_name in FILE_RESULT_TOOLS:
            working_memory.clear()
        if structured:
            return failed
        if raise_errors:
            raise ToolExecutionError(message) from error
        return message
