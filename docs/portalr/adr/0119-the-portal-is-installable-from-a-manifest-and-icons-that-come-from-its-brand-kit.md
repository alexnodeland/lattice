# ADR-0119: The portal is installable from a manifest and icons that come from its brand kit

**Status:** Proposed
**Date:** 2026-12-26
**Deciders:** Alex Nodeland
**Implements:** the manifest of [#1425](https://github.com/alexnodeland/lattice/issues/1425), without its service worker and its iPhone hint, which come with web push ([#952](https://github.com/alexnodeland/lattice/issues/952))

## Context

Web push reaches an iPhone only for a site added to its home screen, so the portal has to be installable: a [web app manifest](https://www.w3.org/TR/appmanifest/) and raster icons. The name, the colours and the icons belong to the deployment, as the title, the favicon and the theme colour already do ([RFC-0007](../../rfcs/0007-portalr-brand-kits.md), [ADR-0056](0056-brand-kits-token-layers-loading-and-validation.md)): a white-labelled portal installs as its own product, never as portalr.

Three things stood in the way. The UIs are static files that portalr serves, and a manifest is a file the deployment has to answer for, so it can't be built into them. A kit has an SVG mark and a favicon but no PNG: a manifest names raster icons, an iPhone takes only an opaque 180 pixel one, and a maskable icon needs its mark inside a safe zone. And the repository has no rasteriser (no Pillow, Cairo or resvg), which a new dependency for four files isn't worth.

## Decision

- **portalr serves each UI's manifest,** at `/portalr/app.webmanifest` and `/portalr/admin.webmanifest`, beside the UIs and not in them, where their routes and Vite's development proxy don't take it. It is written at start from the deployment's look: `display: standalone`; `name` from `identity.app` or `identity.admin`; `short_name` the same cut to 12 characters between words; `theme_color` and `background_color` the kit's light paper; `description` its tagline where it has one; `start_url`, `scope` and `id` the UI's own path, so a changed brand is still the app people installed. Each UI is an install of its own.
- **The page's head says the same,** put in the index at start with the title, as the kit's already is, for a portal with no kit too: the manifest link, a `theme-color` for each colour scheme, `apple-touch-icon`, and the metas iOS opens a home-screen page without its browser chrome by (`apple-mobile-web-app-capable` and the title; the status bar left at its default, so the page never draws under it). `viewport-fit=cover` and the safe areas were already in the UIs, and are unchanged.
- **It is served to anyone.** A browser fetches a manifest without credentials, so the route is as open as the index, and holds no more than the index's head shows a visitor who hasn't signed in. The brand is the deployment's: a brand per tenant, which isn't in a kit yet, would be known only after sign-in, and the install would use the deployment's.
- **A kit's icons are four PNGs in `assets.icons`:** `192`, `512`, `maskable` (512, filled to its edges, its mark inside the central circle of 80% of its side), and `apple` (180, opaque). The loader checks each by its header: a PNG, 8 bits to a channel, exactly its size, no alpha channel where one mustn't have it, at most 256 KB. They are served with the kit's other files under its hash. The block is optional, so a kit written before it still loads; `validate` and `--json` say, as a note and not a fault, that a kit without it can't be installed.
- **A kit without icons gets a manifest with none,** and no `apple-touch-icon`. It never gets portalr's, which would install another product's picture under its name. Browsers then don't offer to install it, as `validate` said.
- **The icons come about when the kit is built, not when it is served.** `portalr brand icons` draws all four from the kit's light mark over its light paper, with the standard library alone: a scanline rasteriser over `polygon`, `rect` and `circle` shapes with a `#rrggbb` fill, four sampled rows to a pixel and exact coverage across it, and a PNG encoder. A mark with anything else, a `path`, a stroke, a class or a gradient, is refused with the shape named, and the kit brings its PNGs.
- **portalr's own icons are generated, not drawn:** `moon run portalr:brand` draws them from its two marks (`docs/portalr/assets/brand`) over the default kit's paper into `brand/default/install/`, beside the stylesheet it already writes. A test draws them again and compares decoded pixels, so a mark that changes fails until they are. The wheel carries them (`check_wheel.py`).
- **The policy names `manifest-src 'self'`,** which `default-src` already gave it, so a widening is a visible change; the icons are fetched under `img-src 'self' data:`.

## Options considered

### Option A: Icons drawn when the kit is built, from a mark of plain shapes (chosen)

| Dimension | Assessment |
|---|---|
| Complexity | Medium: about 200 lines and no dependency |
| Kit authors | A plain mark is drawn for them; any other brings PNGs |
| Run time | None: PNGs are files |

**Pros:** No dependency; the icons are checked and served like every file of a kit; portalr's own use the same path as a kit's.
**Cons:** It draws only polygons, rects and circles, so the two example kits, whose marks are curves, need PNGs from the designer.

### Option B: A rasteriser dependency, drawing any mark at serve time

A new binary or wheel (Pillow with its SVG backend, CairoSVG, resvg) on every deployment's image, to draw whatever the SVG allow-list admits, at start.

**Pros:** Any kit installs with no extra step.
**Cons:** A native dependency in the wheel for four files; icons a kit author never sees until a phone does, and whose maskable safe zone no one checked; a start that fails on a system library.

### Option C: Serve the SVG mark in the manifest

Chrome accepts an SVG icon; iOS and several launchers don't, and a maskable one can't be checked.

**Cons:** It doesn't install on iPhones, which is what the manifest is for.

## Trade-off analysis

The deployment's names and colours decide the install, so they are the kit's; the pictures are the part that needs pixels. Drawing them where the kit is made keeps a dependency out of every deployment and puts the result where an author can look at it and replace it, and the loader's check holds whatever made them. The limit, that only plain shapes are drawn, costs a kit with a curved mark four PNGs, once.

## Consequences

- A portal installs on Chromium and, by its icon and metas, can be added to an iPhone's home screen, in its deployment's own name and colours; admin installs separately.
- Every deployment's index is now rewritten at start, a portal with no kit included: a build whose index has no single `<title>` and `</head>` fails the start, as a kit's always did.
- Kits written before this load unchanged, with a note. portalr's `template` kit brings icons; `calm` and `nightshade` don't, and won't install until their designers draw PNGs.
- **Left for the owner:** a `short_name` for a name past 12 characters is a cut between words, so the template's "Your product" and "Your product admin" are both "Your product" on a home screen; a kit can't set its own yet, and may want an `identity.short`. A per-tenant brand is not in a kit, so none is installed per tenant.
- The service worker and the iPhone hint (#1425) come with web push. Chromium needs no service worker to offer installation; whether a later Chromium asks for one again is not known.
- Not tried: a real iPhone or Android phone. The check is Chrome's own, headless: the manifest, its icons, and its installability errors (none for a kit with icons; "no suitable icon" for one without).

## Action items

1. [x] The manifest, the head, the policy, and the default icons (portalr).
2. [x] `assets.icons`, its checks, and `portalr brand icons`.
3. [x] The guides: adding the portal to a phone or a desktop, and a kit's icons.
4. [ ] Draw `calm`'s and `nightshade`'s icons, or let `brand icons` draw a path.
5. [ ] The service worker and the iPhone hint, with web push (#952).
