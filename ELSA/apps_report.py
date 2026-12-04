"""One-shot report of the apps ELSA can see and whether Accessibility really works.

    cd ELSA && .venv/bin/python apps_report.py

(Run with the project's own Python so every dependency is found. If something is
missing, the real error is printed instead of a bare "No module named".)"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))          # always use THIS folder's packages


def main() -> int:
    print(f"Python  : {sys.version.split()[0]}  ({sys.executable})")
    print(f"Folder  : {HERE}")
    print(f"tools/mac files: {sorted(p.name for p in (HERE / 'tools' / 'mac').glob('*.py'))}\n")
    try:
        from tools.mac import app_catalog, ax_probe
    except Exception as error:         # show WHY, not just "no module"
        print(f"❌ Could not import the app catalog: {type(error).__name__}: {error}")
        return 1

    print("== Accessibility ==")
    print(json.dumps(ax_probe.probe_accessibility(), ensure_ascii=False, indent=2), "\n")

    print("== Installed apps ==")
    catalog = app_catalog.load_catalog(rescan=True)
    print(json.dumps(app_catalog.summarize(catalog), ensure_ascii=False, indent=2), "\n")
    for item in catalog:
        print(f"{item['name']:34} {app_catalog._flags(item):48} UI:{item['ui_readability']:8} {item['bundle_id']}")
    print(f"\nSaved: {app_catalog.CATALOG_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
