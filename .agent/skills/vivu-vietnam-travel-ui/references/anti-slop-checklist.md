# Vi Vu Synthesized Anti-Slop & Accessibility Checklist

Combines `impeccable` (hierarchy/polish), `unslop-anything` (static slop scan), and `web-design-guidelines` (A11y/web craft) under `DESIGN.md`:

## 1. Visual Craft & Anti-Slop
- [ ] **No nested bordered boxes** inside cards (use hairline `1px` dividers or subtle background shifts instead of box-in-box).
- [ ] **No glowing gradients or heavy drop shadows** on data cards.
- [ ] **No emoji clutter** in headings, buttons, badges, or status pills (use clean Vietnamese text or restrained SVG icons).
- [ ] **No icon-in-tinted-square spam** on every list row.
- [ ] **No `backdrop-filter` on repeating grid cards** (reserve blur `12px–16px` for navbar, hero command bar, and modals).
- [ ] **No leaked developer strings** (no raw `/api/...` paths, internal model names, or Stitch state-switcher bars in user-facing UI).

## 2. Vietnamese Domain & Data Honesty
- [ ] `rating == 0` or `null` renders `"Chưa có đánh giá"` (never `0.0` stars).
- [ ] Unknown price renders `"Chưa xác định"` / `"Chưa rõ giá"` (never `"0 ₫"`).
- [ ] Estimates labeled `"Ước tính"`; `recommendation_score` labeled `"Độ phù hợp đề xuất"`.
- [ ] All VND amounts, distances, durations, and KPIs use `tabular-nums`.

## 3. Web Guidelines & Accessibility
- [ ] Every interactive element has visible `:focus-visible` (`2px` Jade Teal ring).
- [ ] No `<div onclick>` or `<span>` acting as a button without `role="button"` + keyboard handler — prefer native `<button>` / `<a>`.
- [ ] Drawers and modals close on `Escape` and restore trigger focus.
- [ ] Light and Dark modes both meet `>= 4.5:1` text contrast (watch Warm Gold text on light backgrounds: use `#A16207` / `#B8862D`, not pale `#DFB664`).
- [ ] Zero horizontal overflow (`scrollWidth <= innerWidth`) at `1366x768`, `1280x800`, and `390x844`.
