# ELSA Persian typography update

This is a UI-only readability pass; assistant behavior and the Python engine are unchanged.

- Bundles the Arabic/Persian subsets of Vazirmatn locally through `@fontsource/vazirmatn` 5.3.0.
- Uses regular 400 and bold 700 weights. No runtime Google Fonts request is needed for Persian glyphs.
- Persian chat paragraphs are detected and receive `lang="fa"`, RTL direction, 15–17 px sizing,
  and 1.85 line height.
- The composer uses a larger 14–16 px input size, automatic text direction, and Vazirmatn for
  Persian glyphs while Latin characters keep the existing monospace HUD font.
- Persian confirmation buttons also use Vazirmatn.
- English HUD labels, code blocks, colors, panels, animations, and the overall cyberpunk look remain unchanged.

Font license: SIL Open Font License 1.1 (OFL-1.1), copyright 2015 The Vazirmatn Project Authors.

## Verification
- Existing seven backend/identity regression tests pass.
- CSS parser check: 145 rules, no parse errors.
- The full Vite/Electron build was not run in this environment because npm dependency
  installation did not complete within the execution window. The launcher checks for the
  Vazirmatn package and installs it if missing, even when an older `node_modules` folder exists.
