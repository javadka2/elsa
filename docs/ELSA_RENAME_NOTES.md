# ELSA identity migration — Stage 1

This release changes the product identity from EDITH to ELSA only.

## Changed
- Project root: `ELSA-full/`
- Python engine directory: `ELSA/`
- Launcher: `Start ELSA.command`
- HUD component, stylesheet, and bridge hook filenames now use ELSA.
- Visible names in the HUD, Electron window, chat labels, notifications, prompts,
  shutdown phrases, and documentation now use ELSA / السا.
- The SQLite database is now `ELSA/data/elsa.db`. If `edith.db` exists and
  `elsa.db` does not, it is copied using SQLite's backup API. The old database
  is not deleted or modified.

## Compatibility
- Old `EDITH_*` and `VITE_EDITH_*` environment variables remain accepted as
  fallbacks. New configuration should use `ELSA_*` / `VITE_ELSA_*`.
- `remove_legacy_voice_leftovers.py` intentionally retains old EDITH paths and
  identifiers because its job is to remove artifacts from the previous install.
- Python module names and tool contracts were renamed consistently where they
  were product-facing, but tool names, model configuration, and behavior were
  not intentionally redesigned.

## Scope
No Groq integration, stability fixes, router changes, deep-search changes,
vision changes, or new capabilities are included in this stage.
