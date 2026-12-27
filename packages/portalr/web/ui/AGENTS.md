# AGENTS.md: @portalr/ui

[web/AGENTS.md](../AGENTS.md) applies; this adds what is specific to `ui`.

- Import only client's types from `@portalr/client` ([ADR-0015](../../../../docs/portalr/adr/0015-the-chat-components-and-streamdown.md)); export what app and admin use from `src/index.ts` or the subpaths in `package.json`'s `exports`.
- Tests run in Chromium through Vitest's browser mode, twice: light and dark, with reduced motion (`vitest.config.ts`). Install the browser with `moon run ui:chromium`. Check a colour in both schemes.
- `*.screenshot.test.tsx` run only where `CI` is set, against Linux baselines in `src/__screenshots__/`. Don't generate baselines locally. To add or update one, take the `ui-screenshots` artifact from the failed Check job, review it, and commit its `-reference` (new) or `-actual` (changed) file without that suffix ([CONTRIBUTING.md](../../../../CONTRIBUTING.md)).
- A surface is one of three recipes in `src/styles.css` (portalr ADR-0103): `as-glass-thick` for what the page's words pass beneath (the side panel, a bar, a menu, a dialog, the composer), `as-glass` for what only the light is behind (the sign-in panel), and `as-card` for what is part of the page. A card has no blur: a list may hold hundreds. An element with a mask, an opacity or a filter cuts the glass inside it off from the page, so make that element the glass itself (`as-held` for the cards in it), as the tray does. `--wash`, `--subtle` and `--card` are translucent: a test reads their contrast through `over()` (`src/test/colours.ts`).
- The app's frame is `SideShell` ([ADR-0105](../../../../docs/portalr/adr/0105-the-apps-frame-is-a-side-panel-and-a-phones-places-are-along-its-foot.md)), and admin's `RailShell`. A test's frame is narrower than 1024 pixels, whatever the window it is in (`src/test/window.ts`), so the panel is folded and what it holds isn't on the page: give the test a wide one (`page.viewport(1280, 800)`), or press "Show the panel".
- `src/tokens.css` is written by `moon run portalr:brand`; edit the brand kit, not the file.
- `src/glyphs/` is written by `moon run ui:icons` from `icons.json` (the kit's name for each icon, and the Phosphor icon it is) and `@phosphor-icons/core`; edit `icons.json`, not the files. Name a glyph as `glyphs.name`: a computed lookup keeps every glyph in the first page. A new icon also costs bytes of `../size-budget.json`'s chunks.
- `csp/policy.txt` is held to the router's CSP by a portalr test; change them together.
- Fonts under `fonts/` are checked against upstream by `portalr:liberation`; don't replace them by hand.
