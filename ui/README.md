# ELSA Optical HUD — Reference-Matched Desktop Edition (v11)

A React + Vite + Three.js HUD designed for transparent desktop overlay use through Electron.

## What changed in v11
- Reworked the full-screen perimeter into a layered, angular cyan-blue cyberpunk frame with a second trace that follows the outside edge instead of forming a plain inset rectangle.
- Rebuilt the bottom HUD as one connected chassis: wide horizontal left/right panels connect directly to a taller, narrower center orb panel.
- Increased the blue/cyan edge intensity, glow, inner detailing, and glass contrast so the HUD stays visible over both light and dark wallpapers.
- Enlarged the animated orb slightly while preserving its panel bounds.
- Kept the desktop/background transparent; no wallpaper image is included or applied.

## v12 changes
- Glass panels: translucent tinted navy with a specular highlight, so the desktop shows through. Tune opacity in the \`background\` of \`.glass-panel\` and \`.main-hud-panel\`.
- Taller, narrower center orb panel; wider, shorter left/right panels; larger orb and rings.
- Denser cyberpunk frame: double outline, tick rails, corner traces, glowing nodes, dock tabs.
- Native blur behind the dock (macOS): \`electron/main.mjs\` opens a second click-through vibrancy window under the dock; the renderer reports the dock rectangle through \`elsaDesktop.reportDock\`. Change \`BLUR_MATERIAL\` (\`hud\` darker, \`under-window\` lighter) in \`main.mjs\`. It is hidden in fullscreen and does not run in the browser preview or on Windows/Linux.
- \`DockComets.jsx\`: animated blue comets and twinkling stars in the empty chassis area around the panels (panels are clipped out). Tune \`COMET_COUNT\`, speed and length at the top of the file.
- Note: \`backdrop-filter\` (\`--glass-blur\`) can only blur things inside the page. In a transparent Electron window it cannot blur the desktop behind it; that needs OS-level vibrancy.

## Install
\`\`\`bash
npm install
\`\`\`

## Browser preview
\`\`\`bash
npm run dev
\`\`\`
Open the local Vite URL printed in the terminal.

## Desktop overlay
\`\`\`bash
npm run electron:dev
\`\`\`
DevTools stay closed by default. To open them on start: \`ELSA_DEVTOOLS=1 npm run electron:dev\` (or press Cmd+Option+I in the window).

## Production build
\`\`\`bash
npm run build
\`\`\`

## Notes
- Browser transparency is limited by the browser window. Use Electron mode for the transparent desktop overlay.
- The project source has been updated in \`src/components/elsa-hud.css\` and \`src/components/OrbScene.jsx\`.

## Persian typography update
- Persian chat messages use a bundled, self-hosted Vazirmatn Arabic/Persian subset.
- Persian messages are automatically detected and rendered right-to-left at 15–17 px with more generous line spacing.
- The composer uses a larger 14–16 px size and automatic text direction.
- English HUD labels, code blocks, and the existing cyberpunk visual style are unchanged.
- The Vazirmatn package is installed with the normal first-run \`npm install\` step.

## Emotion Intelligence panel
- Adds a top-right companion overlay that mirrors the Web Intelligence panel's width, height, glass treatment and HUD typography.
- The default view shows 14 core emotions; the ALL 33 view exposes every dimension currently defined by the Python Emotion Engine.
- Each emotion has its own color-coded 0–100 bar. Bar widths animate only when real values arrive from the engine; the UI does not generate synthetic mood values.
- The panel consumes the WebSocket event \`{"type":"emotion","values":{...},"relational_mode":"open","active_emotions":[],"updated_at":"..."}\`. A \`hello\` frame may include the same snapshot under \`emotion\`.
- The WebSocket bridge already forwards generic engine events. The live panel remains in WAITING state until the conversation runtime publishes an emotion snapshot; connecting the semantic appraiser to the conversation lifecycle is a separate backend integration step.
- Set \`VITE_ELSA_EMOTION_PANEL=0\` to hide the panel.
