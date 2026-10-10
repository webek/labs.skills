# UX specification — <project name>

- Covers: <UC IDs with a UI>, <usability and accessibility NFR IDs>
- Status: draft
- Platforms: <web | iOS | Android | desktop> (from the brief, section 5)

## 1. Personas
One per role from the use cases: goal, context of use, devices, skills, accessibility needs.

## 2. Information architecture
Sitemap (Mermaid) and the navigation model (web: menu; iOS: tab bar + navigation stack; Android: navigation bar or drawer + top app bar).

## 3. Design tokens
| Token | Value | Source |
|---|---|---|
| `--accent` | | branding |
| `--font` | | branding / platform |
| `--radius`, spacing scale | | |

Dark mode: <supported / not supported — reason>.

## 4. Components
List with the states each one has (default, focus, pressed, disabled, error, loading).

## 5. Responsive and platform rules
- Web: breakpoints and what changes at each.
- Mobile: frame 390 × 844 CSS px; safe areas (notch / Dynamic Island, home indicator, gesture bar); touch targets at least 44 pt (iOS) and 48 dp (Android); text scales with the system font size up to 200 % without loss; portrait and, if required, landscape.
- iOS follows Human Interface Guidelines, Android follows Material 3; where the platforms differ (navigation, back, dialogs, date pickers), the prototype shows both variants.

## 6. Accessibility
WCAG 2.2 AA: contrast, focus, keyboard (web), screen readers (VoiceOver, TalkBack): labels for every control, logical reading order, errors announced.

## 7. Microcopy
Tone, terminology from the glossary, exact messages from the business rules (`BR-…`).

## 8. Screen inventory
| Screen file | UC IDs | States shown | Platforms |
|---|---|---|---|
| `login.html` | UC-001 | default, error, loading, offline | iOS, Android |

## 9. Device behaviour (mobile apps)
What the HTML prototype shows only as a simulation, and where the real behaviour is verified. Write "Not applicable — <reason>" for rows that do not apply.

| Device feature | Used by | Shown in the prototype as | Verified in |
|---|---|---|---|
| Permission dialogs (camera, location, notifications, contacts) | UC-… | screen with the system dialog, marked `simulated` | verification (Maestro/Appium), UAT on devices |
| Push notifications | UC-… | notification banner screen and the screen it opens | verification, UAT |
| Offline / poor connection | UC-… | offline banner and the cached state | verification |
| Camera, scanner, biometrics, location, maps with gestures | UC-… | static screen with the result | verification, UAT |
| System back (Android) and swipe back (iOS) | all | back links | UAT |
| App update required, first run (onboarding) | — | dedicated screens | UAT |

## 10. How to view the prototype
- Computer: open `prototype/index.html`, or the Mockups view of the dashboard (comments become `FB-###`).
- Phone (mobile apps): see `sdlc-ux-mockups` → "Mobile apps" → "View on a phone".
