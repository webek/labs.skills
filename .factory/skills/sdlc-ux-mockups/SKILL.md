---
name: sdlc-ux-mockups
description: Produces the UX specification and a clickable HTML prototype covering every use case with a UI, ready for client review at gate G1. Use in phase `ux`, or when screens for a new or changed use case are needed.
---

# UX and clickable prototype

Goal: the client clicks through the application before any production code exists. Lead subagent: `ux-designer`. Outputs in `docs/04-ux/`.

Apps without a UI (API, CLI, worker): skip the prototype, write `ux-spec.md` with API examples or CLI transcripts per UC instead, then go to G1.

## Steps

1. Read UC files (UI notes, flows, business rules, error flows), brief (branding, platforms, accessibility), NFRs.
2. **UX spec** `ux-spec.md` from [assets/ux-spec.md](assets/ux-spec.md): personas from roles, information architecture (sitemap), navigation model, design tokens (colors, typography, spacing from branding), component list, responsive breakpoints, accessibility rules (WCAG 2.2 AA: contrast, focus, keyboard, labels), microcopy tone, a screen inventory table: screen → UC IDs → states → platforms, and for mobile apps the device behaviour table (what the prototype only simulates and where it is verified).
3. **Prototype** `prototype/`: static HTML + CSS + minimal vanilla JS, no build step, opens from `prototype/index.html` by double-click.
   - `index.html` lists all screens grouped by role, each with its UC IDs.
   - One HTML file per screen; links and buttons navigate along the UC main and alternative flows.
   - Show empty, loading, error, and validation states (toggle via buttons or separate pages) using the exact messages from the UC business rules.
   - Mobile apps (iOS, Android): follow **Mobile apps** below. Desktop apps: render inside a window frame.
   - Keep all screens in one flat folder (`prototype/*.html`, shared files in `prototype/assets/`).
   - Use realistic synthetic data in the docs language; never real personal data.
   - Add `data-uc="UC-###"` on each screen's `<main>` so screens trace to UCs.
4. **Self-check**: open every page path-wise (all links resolve, no 404 between files), every UI UC reachable from `index.html`; mobile apps: every screen in each platform from the brief and in dark mode if supported, and every row of the device behaviour table has its screen.
5. **Review**: `business-analyst` checks each UC flow is clickable end to end; `qa-engineer` checks accessibility basics (and for mobile apps touch targets, safe areas, and the device-state screens). Fix findings.
6. Mark checkpoint `CP-###` "Clickable prototype" (non-blocking), then run `sdlc-gate-review` for **G1**.

## Mobile apps (iOS, Android)

The HTML prototype is the G1 deliverable for mobile apps too: it shows every screen, flow, message, and state, and it runs on a real phone in the browser. Native gestures and device features are only simulated; the device behaviour table in `ux-spec.md` says so, and the verification phase (Maestro/Appium) and UAT on devices check the real behaviour.

1. **Device frame and platform switch.** Copy [assets/device/device.css](assets/device/device.css) and [assets/device/device.js](assets/device/device.js) to `prototype/assets/` and start each screen from [assets/device/screen-template.html](assets/device/screen-template.html). Set `data-platforms` on `<html>` to the platforms in the brief (`ios`, `android`, or `ios,android`). `?platform=ios|android&theme=light|dark` selects the variant; `device.js` keeps both on every link and form, and fills the toolbar (index, platform, dark mode). On a narrow screen the frame disappears and the prototype fills the phone's display.
2. **Platform conventions.** iOS follows the Human Interface Guidelines (navigation bar with back on the left, tab bar at the bottom, sheets, iOS date and time pickers); Android follows Material 3 (top app bar, navigation bar or drawer, floating action button, Material dialogs and pickers). When the app targets both, the screens differ where the platforms differ (`[data-platform]` selectors in `prototype/assets/app.css`), and `index.html` offers both variants.
3. **Required device-state screens** for every UC that touches them: system permission dialogs (camera, location, notifications, contacts), push notification and the screen it opens, offline / poor connection, app update required, first run (onboarding), dark mode. Mark simulated system UI with the class `simulated`.
4. **Sizes.** Content stays inside the safe areas (notch or Dynamic Island, home indicator, gesture bar; shaded in the frame); touch targets are at least 44 pt (iOS) and 48 dp (Android), enforced by `device.css`; text survives the system font size at 200 %; landscape only if an NFR asks for it.
5. **View on a phone.** For a human (an agent never opens a network listener): in the same Wi-Fi network run `python -m http.server 8000 --bind 0.0.0.0 --directory docs/04-ux/prototype`, open `http://<computer IP>:8000/?platform=ios` (or `android`) on the phone, and stop the server with Ctrl+C afterwards. Windows asks to allow Python through the firewall for private networks only. The prototype contains only synthetic data. Without a phone: Chrome DevTools device mode (Ctrl+Shift+M) or Safari's Responsive Design Mode.
6. **Native prototype (optional).** When native interaction is itself a project risk (camera scanning, maps with gestures, offline sync), a prototype in the chosen stack (Expo/React Native, Flutter, SwiftUI, Jetpack Compose) can follow the architecture ADRs. It is a `Q-###` (it takes time and fixes the technology before G1) and complements the HTML prototype; it does not replace it.

## Mockup feedback (`FB-###`)

Reviewers pin comments on prototype screens in the dashboard, or add them by hand from [assets/feedback.md](assets/feedback.md). Each is `docs/04-ux/feedback/FB-###-<slug>.md` with `Screen:`, `Anchor:` (position in % of the screen), `Covers:`, and `Status:` (`open`, `in-progress`, `fixed`, `rejected`, `closed`).

1. The orchestrator collects all `open` items and briefs **one** `ux-designer` with the list, so related comments on the same screen are fixed together.
2. The designer sets `in-progress` and works on the `ux` phase branch while that phase runs; later on branch `fix/FB-###-<slug>` from `origin/main` (first ID of the batch). It groups items by screen and fixes the prototype and `ux-spec.md`.
3. Per item: write the **Resolution**, set `fixed` (or `rejected` with the reason), and report `python sdlc/tools/events.py emit --type feedback.fixed --role ux-designer --ids FB-###`.
4. Before G1, fixes go in directly. After G1, an item that changes behavior or scope becomes a `CR-###` (`sdlc-change-request`); the FB links it in **Resolution**.
5. Only a human sets `closed` or reopens an item (`open`).

## Done when

The DoD for `ux` in `sdlc/process.md` is met and the G1 package is sent.
