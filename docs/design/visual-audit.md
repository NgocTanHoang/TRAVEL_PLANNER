# Vi Vu — Visual & Anti-Slop Audit Report (`1366x768`)

**Date:** 2026-12-15  
**Scope:** Read-only audit against `DESIGN.md`, `.agent/skills/vivu-vietnam-travel-ui/`, `impeccable`, `unslop-anything`, `web-design-guidelines`, and Stitch wireframe project `8991905903722464238` (`design_refs/stitch/`).

---

## 1. Live Playwright Runtime Verification (`1366x768`, `scale=1`)

Tested authenticated (`admin`) across both **Dark Mode** (`html[data-theme="dark"]`) and **Light Mode** (`html[data-theme="light"]`) with `manage.py check` passing (`0` issues):

| Route | Dark Mode (`#0B1114`) | Light Mode (`#F7FAF9`) | Overflow (`1366px`) | Console / HTTP 4xx-5xx |
| :--- | :--- | :--- | :--- | :--- |
| `/` (Landing) | `HTTP 200` | `HTTP 200` (`rgb(247, 250, 249)`) | `False` (`1366/1366`) | `0` / `0` |
| `/planner` (Planner) | `HTTP 200` (`rgb(11, 17, 20)`) | `HTTP 200` (`rgb(247, 250, 249)`) | `False` (`1366/1366`) | `0` / `0` |
| `/explore` (Explore) | `HTTP 200` (`rgb(11, 17, 20)`) | `HTTP 200` (`rgb(247, 250, 249)`) | `False` (`1366/1366`) | `0` / `0` |
| `/assistant` (Vivu AI) | `HTTP 200` (`rgb(11, 17, 20)`) | `HTTP 200` (`rgb(247, 250, 249)`) | `False` (`1366/1366`) | `0` / `0` |
| `/trips` (My Trips) | `HTTP 200` (`rgb(11, 17, 20)`) | `HTTP 200` (`rgb(247, 250, 249)`) | `False` (`1366/1366`) | `0` / `0` |
| `/accounts/profile/` | `HTTP 200` (`rgb(11, 17, 20)`) | `HTTP 200` (`rgb(247, 250, 249)`) | `False` (`1366/1366`) | `0` / `0` |
| `/admin/ai-ops/` | `HTTP 200` (`rgb(11, 17, 20)`) | `HTTP 200` (`rgb(247, 250, 249)`) | `False` (`1366/1366`) | `0` / `0` |

---

## 2. Static Code & `unslop-anything` Audit Findings

Static scan (`node .agent/skills/unslop-anything/scripts/detect.js vivu_frontend/templates vivu_frontend/static/css vivu_backend/apps/users/templates --platform web --json`) reported **418 raw hits** (triaged below into real backlog items vs. acceptable/legacy patterns):

### Priority 1 — `DESIGN.md` Token & Geometry Drift
1. **Border Radius Tokens (`vivu_frontend/static/css/vivu-theme.css:42-44`)**:
   - Currently `--radius-control: 8px`, `--radius-card: 12px`, `--radius-panel: 16px`.
   - `DESIGN.md` specifies `6px` for controls/buttons/inputs and `8px` max for cards/panels/modals.
2. **Focus Ring Suppression (`focus-removed`: 8 hits)**:
   - `vivu_frontend/static/css/vivu-planner.css:777` (`outline: none;`) and `vivu_frontend/templates/ai_chat.html:227` (`#chat-input` borderless textarea) should verify explicit `:focus-visible` (`2px solid var(--state-focus-ring)`) ring visibility.

### Priority 2 — Legacy Visual Slop Cleanup (`impeccable polish` / `unslop-anything`)
1. **Gradient Text (`gradient-text`: 10 hits)**:
   - `vivu_frontend/static/css/ui-improvements.css:150-152,347-349` and `vivu_frontend/templates/admin/login.html:36-38` still use `-webkit-background-clip: text` gradients instead of crisp solid `var(--text-primary)` / `var(--brand-teal)`.
2. **Glow Shadows & Hover Scaling (`glow-shadow`: 83 hits, `hover-scale`: 88 hits)**:
   - Concentrated in legacy `ui-improvements.css` and `animations.css` (`opacity: 0` initial reveal rules). Prefer subtle `1px` border highlight or `var(--state-hover)` over scale transforms and glowing shadows.
3. **Emoji Clutter (`emoji-icon`: 52 hits)**:
   - Audit template labels/empty-state copy across older templates and replace decorative emojis with clean Vietnamese copy or restrained SVG icons.
4. **Light-Mode Gold Contrast**:
   - Keep `--accent-gold` (`#D4A853`) for borders/badges with soft backgrounds (`--accent-gold-soft`), and use `--status-warning` (`#A16207` / `#B8862D`) whenever gold/amber appears as text on Light Mode surfaces (`>= 4.5:1`).

---

## 3. Stitch Wireframe (`8991905903722464238`) Alignment Summary

- **Aligned:**
  - Landing (`/`): 3-tier editorial hero over progressive video with `#landing-command-form` and 3 glass capability cards.
  - Planner (`/planner`): Compact Steps 1–3 with sticky `#trip-summary`; Step 4 uses the 2-column Stitch layout (day tabs + weather strip + timeline left, 1 synchronized Leaflet map right, 4-category budget bar).
  - Workspaces (`/explore`, `/assistant`, `/accounts/itineraries/<id>/`): Full-viewport or 2-column map-synced layouts with zero horizontal overflow at `1366x768`.
- **No breaking changes** were applied during this audit; all findings above are queued as safe, incremental visual-polish tasks.
