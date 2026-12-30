# V4 Mission Control visual verification

Verified on 2026-12-30 against the deterministic `?fixture=<state>` previews in Google Chrome.

## Rendered evidence

- [Continuous setup at an exact 320 CSS-pixel viewport](visual-review/setup-320.png)
- [Active V3 work at a 768-pixel viewport](visual-review/working-768.png)
- [Regression recovery at a 1440-pixel viewport](visual-review/regression-1440.png)

The narrow render was captured through Chrome DevTools device metrics rather than an outer window resize. At 320 CSS pixels, `documentElement.clientWidth` and `scrollWidth` were both 305 pixels after the vertical scrollbar, confirming no horizontal page overflow. The page contained one `h1`.

Keyboard focus was moved to the first mission-mode radio control and Chrome reported a three-pixel focus outline. With `prefers-reduced-motion: reduce` emulated, the media query matched and the document reported zero active animations. Statuses use text and symbols in addition to green, amber, or red styling.

The setup, working, and regression fixtures exercise the densest responsive setup form, the medium live-cycle hierarchy and controls, and a wide terminal recovery state. The fixture catalog also provides observing, deciding, evaluating, paused, completed, cycle-limit, time-limit, blocked, no-action, cancellation, and approval-boundary previews for focused review.
