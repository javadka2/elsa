"""A catalog of every installed app and the ways ELSA can control each one.

Nothing here is a per-app list: it is read from the app bundles themselves.
  - scriptable      the app ships an AppleScript dictionary (Pages, Numbers, Mail, Finder, Calendar, Music...)
  - url_schemes     it answers to links such as tg://, facetime://, mailto:
  - app_intents     it publishes actions that Shortcuts can run
  - toolkit         native / electron / chromium / qt / flutter / java (affects how well the UI can be read)
Every GUI app can additionally be reached through the Accessibility tree (read UI, press buttons,
menus) and through the screen (vision); those are listed as "universal" paths.
"""
from __future__ import annotations

import json
import plistlib
import time
from pathlib import Path

from config import BASE_DIR
from tools.mac.common import msg
from tools.result import ToolResult

CATALOG_PATH = BASE_DIR / "data" / "app_catalog.json"
APP_ROOTS = [
    Path("/Applications"),
    Path("/System/Applications"),
    Path("/System/Cryptexes/App/System/Applications"),    # Safari lives here on recent macOS
    Path("/System/Library/CoreServices/Applications"),
    Path.home() / "Applications",
]
MAX_DEPTH = 2                                             # /Applications/Utilities/X.app, vendor folders
_TOOLKITS = (
    ("Electron Framework.framework", "electron"),
    ("Chromium Embedded Framework.framework", "chromium"),
    ("QtCore.framework", "qt"),
    ("FlutterMacOS.framework", "flutter"),
    ("Sparkle.framework", None),
)
_FOLDED = str.casefold


def _read_plist(path: Path) -> dict:
    try:
        with open(path, "rb") as handle:
            data = plistlib.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _toolkit(contents: Path) -> str:
    frameworks = contents / "Frameworks"
    try:
        names = {item.name for item in frameworks.iterdir()}
    except OSError:
        names = set()
    for framework, label in _TOOLKITS:
        if label and framework in names:
            return label
    if (contents / "PlugIns" / "Java.runtime").exists() or (contents / "Java").exists() or (contents / "runtime").exists():
        return "java"
    return "native"


def describe_bundle(app: Path) -> dict | None:
    contents = app / "Contents"
    info = _read_plist(contents / "Info.plist")
    if not info:
        return None
    resources = contents / "Resources"
    sdef = None
    declared = info.get("OSAScriptingDefinition")
    if declared:
        candidate = resources / str(declared)
        sdef = str(candidate) if candidate.exists() else None
    if sdef is None:
        try:
            found = next(iter(resources.glob("*.sdef")), None)
            sdef = str(found) if found else None
        except OSError:
            sdef = None
    scriptable = bool(info.get("NSAppleScriptEnabled")) or sdef is not None
    schemes: list[str] = []
    for entry in info.get("CFBundleURLTypes") or []:
        if isinstance(entry, dict):
            schemes.extend(str(s) for s in entry.get("CFBundleURLSchemes") or [])
    schemes = list(dict.fromkeys(s for s in schemes if s))
    background = bool(info.get("LSUIElement")) or bool(info.get("LSBackgroundOnly"))
    name = str(info.get("CFBundleDisplayName") or info.get("CFBundleName") or app.stem)
    aliases = [app.stem, str(info.get("CFBundleName") or ""), str(info.get("CFBundleDisplayName") or "")]
    # Bundle identity and localized display names are independent of the
    # product's renamed .app folder. No vendor-specific aliases.
    bundle_id = str(info.get("CFBundleIdentifier") or "")
    if bundle_id:
        aliases.append(bundle_id.rsplit(".", 1)[-1])
    for strings in resources.glob("*.lproj/InfoPlist.strings"):
        localized = _read_plist(strings)
        aliases.extend(str(localized.get(k) or "") for k in ("CFBundleName", "CFBundleDisplayName"))
    aliases = list(dict.fromkeys(a for a in aliases if a.strip()))
    toolkit = _toolkit(contents)
    paths = []
    if scriptable:
        paths.append("applescript")
    if schemes:
        paths.append("url_scheme")
    if (resources / "Metadata.appintents").exists():
        paths.append("app_intents")
    if not background:
        paths += ["accessibility", "keyboard", "vision"]
    return {
        "name": name,
        "file_name": app.stem,
        "aliases": aliases,
        "bundle_id": str(info.get("CFBundleIdentifier") or ""),
        "version": str(info.get("CFBundleShortVersionString") or info.get("CFBundleVersion") or ""),
        "category": str(info.get("LSApplicationCategoryType") or "").replace("public.app-category.", ""),
        "path": str(app),
        "scriptable": scriptable,
        "sdef": sdef,
        "url_schemes": schemes,
        "app_intents": "app_intents" in paths,
        "toolkit": toolkit,
        "background_only": background,
        "control_paths": paths,
        # Electron/Chromium UIs expose little to Accessibility until the app is told to.
        "ui_readability": "limited" if toolkit in {"electron", "chromium"} else ("none" if background else "good"),
    }


def scan_apps(roots: list[Path] | None = None) -> list[dict]:
    found: dict[str, dict] = {}
    for root in roots or APP_ROOTS:
        stack = [(root, 0)]
        while stack:
            folder, depth = stack.pop()
            try:
                entries = list(folder.iterdir())
            except OSError:
                continue
            for entry in entries:
                if entry.suffix == ".app":
                    info = describe_bundle(entry)
                    if info:
                        key = info["bundle_id"] or info["path"]
                        found.setdefault(key, info)      # first root wins (system apps before copies)
                elif depth < MAX_DEPTH and entry.is_dir() and not entry.name.startswith("."):
                    stack.append((entry, depth + 1))
    if roots is None:                                  # Finder lives outside the usual app folders
        finder = Path("/System/Library/CoreServices/Finder.app")
        if finder.exists():
            info = describe_bundle(finder)
            if info:
                found.setdefault(info["bundle_id"] or info["path"], info)
    return sorted(found.values(), key=lambda item: _FOLDED(item["name"]))


def load_catalog(*, max_age_hours: float = 24.0, rescan: bool = False, path: Path | None = None) -> list[dict]:
    path = path or CATALOG_PATH
    if not rescan:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if time.time() - float(data.get("generated_at", 0)) < max_age_hours * 3600 and data.get("apps"):
                return data["apps"]
        except (OSError, ValueError):
            pass
    apps = scan_apps()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"generated_at": time.time(), "apps": apps}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return apps


def identity_names(app: dict) -> set[str]:
    return {str(value).strip().casefold().removesuffix(".app")
            for value in [app.get("name", ""), app.get("file_name", ""), *app.get("aliases", [])]
            if value}


def exact_identity(query: str, apps: list[dict]) -> dict | None:
    wanted = query.strip().casefold().removesuffix(".app")
    if not wanted:
        return None
    ids = [a for a in apps if str(a.get("bundle_id", "")).casefold() == wanted]
    if ids:
        return ids[0] if len(ids) == 1 else None
    hits = [a for a in apps if wanted in identity_names(a)]
    return hits[0] if len(hits) == 1 else None


def resolve_launch_target(query: str, apps: list[dict]) -> dict | None:
    # Never resolve an ambiguous exact name as a prefix. A unique whole-word
    # prefix is for reversible lifecycle actions, not quitting/altering content.
    exact = exact_identity(query, apps)
    if exact:
        return exact if not exact.get("background_only") else None
    wanted = query.strip().casefold().removesuffix(".app")
    if not wanted or len(wanted) < 3 or any(wanted in identity_names(a) for a in apps):
        return None
    hits = [a for a in apps if not a.get("background_only") and
            any(name.startswith(wanted + " ") for name in identity_names(a))]
    return hits[0] if len(hits) == 1 else None


def find_app(query: str, apps: list[dict] | None = None) -> dict | None:
    """Best match by name, file name or bundle id; no guessing between equal candidates."""
    apps = apps if apps is not None else load_catalog()
    wanted = _FOLDED((query or "").strip())
    if not wanted:
        return None
    exact = exact_identity(wanted, apps)
    if exact:
        return exact
    if any(wanted in identity_names(a) or wanted == str(a.get("bundle_id","")).casefold() for a in apps):
        return None
    starts = [a for a in apps if _FOLDED(a["name"]).startswith(wanted) or _FOLDED(a["file_name"]).startswith(wanted)]
    if len(starts) == 1:
        return starts[0]
    contains = [a for a in apps if wanted in _FOLDED(a["name"]) or wanted in _FOLDED(a["file_name"])]
    return contains[0] if len(contains) == 1 else None


def summarize(apps: list[dict]) -> dict:
    return {
        "total": len(apps),
        "scriptable": sum(1 for a in apps if a["scriptable"]),
        "url_scheme": sum(1 for a in apps if a["url_schemes"]),
        "app_intents": sum(1 for a in apps if a["app_intents"]),
        "electron_or_chromium": sum(1 for a in apps if a["toolkit"] in {"electron", "chromium"}),
        "background_only": sum(1 for a in apps if a["background_only"]),
    }


def _flags(app: dict) -> str:
    parts = []
    if app["scriptable"]:
        parts.append("AppleScript")
    if app["url_schemes"]:
        parts.append("links:" + ",".join(app["url_schemes"][:3]))
    if app["app_intents"]:
        parts.append("Shortcuts")
    if app["toolkit"] != "native":
        parts.append(app["toolkit"])
    if app["background_only"]:
        parts.append("menu-bar/background")
    return ", ".join(parts) or "UI only"


def app_catalog(query: str = "", limit: int = 40, language: str = "fa", rescan: bool = False) -> ToolResult:
    apps = load_catalog(rescan=bool(rescan))
    limit = max(1, min(int(limit), 200))
    query = (query or "").strip()
    if query:
        wanted = _FOLDED(query)
        shown = [a for a in apps if wanted in _FOLDED(a["name"]) or wanted in _FOLDED(a["file_name"])
                 or wanted == _FOLDED(a["bundle_id"]) or wanted in _FOLDED(a["category"])]
        if not shown:
            return ToolResult(text=msg(language, "برنامه‌ای با این مشخصات پیدا نکردم.", "I couldn't find a matching app."))
        lines = [f"- {a['name']} ({a['bundle_id'] or '?'}): {_flags(a)}; UI: {a['ui_readability']}" for a in shown[:limit]]
        head = msg(language, f"{len(shown)} برنامه:", f"{len(shown)} apps:")
        more = "" if len(shown) <= limit else msg(language, f"\n… و {len(shown) - limit} مورد دیگر", f"\n… and {len(shown) - limit} more")
        return ToolResult(text=head + "\n" + "\n".join(lines) + more, data={"apps": shown[:limit]})
    stats = summarize(apps)
    head = msg(
        language,
        f"{stats['total']} برنامه نصبه. {stats['scriptable']} تا با AppleScript قابل کنترل، {stats['app_intents']} تا اکشن Shortcuts دارن، "
        f"{stats['url_scheme']} تا لینک اختصاصی دارن؛ همه‌ی برنامه‌های گرافیکی از راه Accessibility و دیدن صفحه هم قابل کار هستن.",
        f"{stats['total']} apps installed. {stats['scriptable']} are scriptable (AppleScript), {stats['app_intents']} publish Shortcuts actions, "
        f"{stats['url_scheme']} have their own links; every GUI app can also be reached through Accessibility and the screen.",
    )
    lines = [f"- {a['name']}: {_flags(a)}" for a in apps[:limit]]
    more = "" if len(apps) <= limit else msg(language, f"\n… و {len(apps) - limit} مورد دیگر", f"\n… and {len(apps) - limit} more")
    return ToolResult(text=head + "\n" + "\n".join(lines) + more, data={"summary": stats, "apps": apps[:limit]})


if __name__ == "__main__":
    import sys

    catalog = load_catalog(rescan=True)
    print(json.dumps(summarize(catalog), indent=2))
    print()
    for item in catalog:
        print(f"{item['name']:34} {_flags(item):48} UI:{item['ui_readability']:8} {item['bundle_id']}")
    print(f"\nSaved: {CATALOG_PATH}", file=sys.stderr)
