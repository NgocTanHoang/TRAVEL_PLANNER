# Vi Vu Playwright Visual QA Protocol

## Standard Viewports & Modes
- **Desktop primary:** `1366x768` (`device_scale_factor=1`)
- **Desktop compact:** `1280x800` (`device_scale_factor=1`)
- **Mobile:** `390x844`
- **Themes:** Verify BOTH `html[data-theme="dark"]` and `html[data-theme="light"]` via theme toggle or `localStorage.setItem('vivu-theme', ...)` + reload.

## Required Checks Per Route (`/`, `/planner`, `/explore`, `/assistant`, `/accounts/hub/`, `/admin/ai-ops/`)
1. **HTTP & Assets:** `200 OK`, `0` failed/404 network requests, `0` uncaught `pageerror` or console `error` logs.
2. **Layout & Overflow:** `document.documentElement.scrollWidth <= window.innerWidth`.
3. **Navbar & Footer:** Top navbar (`#navbar`) does not overlap page headings; workspace pages (`/explore`, `/assistant`, `/accounts/itineraries/new/`) occupy `calc(100dvh - 72px)` without vertical page scroll or footer.
4. **Contrast & Tokens:** Check `getComputedStyle` background/text colors in both themes so no Light-mode page inherits dark backgrounds or light-grey-on-white labels.
