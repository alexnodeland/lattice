# ADR-0119: The portal is installable from a manifest and icons that come from its brand kit

**Status:** Accepted, amended 2026-12-26 (see Amendment)
**Date:** 2026-12-26
**Deciders:** Alex Nodeland
**Implements:** the manifest of [#1425](https://github.com/alexnodeland/lattice/issues/1425), without its service worker and its iPhone hint, which come with web push ([#952](https://github.com/alexnodeland/lattice/issues/952))

## Context

Web push reaches an iPhone only for a site added to its home screen, so the portal has to be installable: a [web app manifest](https://www.w3.org/TR/appmanifest/) and raster icons. The name, the colours and the icons belong to the deployment, as the title, the favicon and the theme colour already do ([RFC-0007](../../rfcs/0007-portalr-brand-kits.md), [ADR-0056](0056-brand-kits-token-layers-loading-and-validation.md)): a white-labelled portal installs as its own product, never as portalr.

Two things stood in the way. The UIs are static files that portalr serves, and a manifest is a file the deployment has to answer for, so it can't be built into them. And a kit has an SVG mark and a favicon but no PNG: a manifest names raster icons, an iPhone takes only an opaque 180 pixel one, and a maskable icon needs its mark inside a safe zone.

## Decision

- **portalr serves each UI's manifest,** at `/portalr/app.webmanifest` and `/portalr/admin.webmanifest`, beside the UIs and not in them, where their routes and Vite's development proxy don't take it. It is written at start from the deployment's look: `display: standalone`; `name` from `identity.app` or `identity.admin`; `short_name` from `identity.short`, or the name cut to 12 characters between words; `theme_color` and `background_color` the kit's light paper; `description` its tagline where it has one; `start_url`, `scope` and `id` the UI's own path, so a changed brand is still the app people installed. Each UI is an install of its own. Admin's `short_name` is its name cut the same way, unless that is the app's, and then "Admin".
- **The page's head says the same,** put in the index at start with the title, as the kit's already is, for a portal with no kit too: the manifest link, a `theme-color` for each colour scheme, `apple-touch-icon`, and the metas iOS opens a home-screen page without its browser chrome by (`apple-mobile-web-app-capable` and the title; the status bar left at its default, so the page never draws under it). `viewport-fit=cover` and the safe areas were already in the UIs, and are unchanged.
- **It is served to anyone.** A browser fetches a manifest without credentials, so the route is as open as the index, and holds no more than the index's head shows a visitor who hasn't signed in. The brand is the deployment's: a brand per tenant, which isn't in a kit yet, would be known only after sign-in, and the install would use the deployment's.
- **A kit's icons are four PNGs in `assets.icons`:** `192`, `512`, `maskable` (512, filled to its edges, its mark inside the central circle of 80% of its side), and `apple` (180, opaque). The loader checks each by its header: a PNG, 8 bits to a channel, exactly its size, no alpha channel where one mustn't have it, at most 256 KB. They are served with the kit's other files under its hash. The block is optional, so a kit written before it still loads; `validate` and `--json` say, as a note and not a fault, that a kit without it can't be installed.
- **A kit without icons gets a manifest with none,** and no `apple-touch-icon`. It never gets portalr's, which would install another product's picture under its name. Browsers then don't offer to install it, as `validate` said.
- **The icons are drawn with resvg, when the kit is built, not when it is served.** `portalr brand icons` draws all four from the kit's light mark over its light paper. The mark first passes the kit's SVG allow-list, since resvg itself reads a file that an `<image>` names by its path. It is then nested in an outer SVG of the icon's side, over a rectangle of the paper, at 0.7 of the side (inside the 80% circle, for the maskable icon), and resvg draws all of it. resvg writes RGBA, and the command writes the icons as RGB, which the loader's rule (no alpha channel on the maskable and Apple icons) then holds with only a header read.
- **resvg is an extra,** `portalr[icons]` (`resvg-py`, MIT, floor 0.3.0, the oldest release that sizes its drawing as asked). Only `portalr brand icons` and `moon run portalr:brand` import it, inside the function that draws, so a running portal never does. Without it the command says in one line which extra to install and exits 1, as for a fault.
- **portalr's own icons are generated, not drawn:** `moon run portalr:brand` draws them from its two marks (`docs/portalr/assets/brand`) over the default kit's paper into `brand/default/install/`, beside the stylesheet it already writes. A test draws them again and compares decoded pixels within a tolerance of 2 in a channel, since resvg's anti-aliased edges may differ a step between platforms and releases. The wheel carries them (`check_wheel.py`).
- **The policy names `manifest-src 'self'`,** which `default-src` already gave it, so a widening is a visible change; the icons are fetched under `img-src 'self' data:`.

## Options considered

### Option A: resvg, as an extra, drawing any mark the loader accepts (chosen)

| Dimension | Assessment |
|---|---|
| Complexity | Low: about 150 lines, of which a PNG's unfiltering and re-encoding are the largest |
| Kit authors | Any allowed mark is drawn for them, curves and strokes included |
| Run time | None: PNGs are files, and a portal never imports resvg |

**Pros:** A maintained renderer, with abi3 wheels, does all the drawing; the example kits and the template get icons from their own marks; portalr's own use the same path as a kit's.
**Cons:** A dependency, though only for the people who build a kit and for this repository's generator; its anti-aliasing may differ a little between platforms, which the drift test allows for; resvg reads a file an `<image>` names by its path, so the allow-list in front of it is load-bearing, and a test holds that.

### Option B: Our own drawing code

A scanline rasteriser in the standard library, as this ADR first proposed, with no dependency.

**Pros:** Nothing to install.
**Cons:** It could draw only polygons, rects and circles, so the example kits' curved marks stayed without icons; it is code to keep right (coverage, joins, curves, strokes) for what a maintained renderer does.

### Option C: Kits bring their own PNGs

The loader checks them and nothing draws them.

**Pros:** No drawing code and no dependency.
**Cons:** Every kit author needs a raster tool and knowledge of the safe zone and of what an iPhone wants, for four files, before the portal installs: a kit would too often stay uninstallable.

### Option D: Serve the SVG mark in the manifest

Chrome accepts an SVG icon; iOS and several launchers don't, and a maskable one can't be checked.

**Cons:** It doesn't install on iPhones, which is what the manifest is for.

## Trade-off analysis

The deployment's names and colours decide the install, so they are the kit's; the pictures are the part that needs pixels. Drawing them where the kit is made keeps resvg out of every running portal and puts the result where an author can look at it and replace it, and the loader's check holds whatever made them. Of the ways to draw them, a maintained renderer beats code of our own that handles fewer marks, and beats asking every author for PNGs.

## Consequences

- A portal installs on Chromium and, by its icon and metas, can be added to an iPhone's home screen, in its deployment's own name and colours; admin installs separately.
- Every deployment's index is now rewritten at start, a portal with no kit included: a build whose index has no single `<title>` and `</head>` fails the start, as a kit's always did.
- Kits written before this load unchanged, with a note. The template, `calm` and `nightshade` bring icons drawn from their marks.
- A kit author can set `identity.short` for a home screen. A per-tenant brand is not in a kit, so none is installed per tenant.
- A home-screen page on an iPhone keeps its own storage, so a person may have to sign in once more.
- The service worker and the iPhone hint (#1425) come with web push. Chromium needs no service worker to offer installation; whether a later Chromium asks for one again is not known.
- Not tried: a real iPhone or Android phone. The check is Chrome's own, headless: the manifest, its icons, and its installability errors (none for a kit with icons; "no suitable icon" for one without).

## Action items

1. [x] The manifest, the head, the policy, and the default icons (portalr).
2. [x] `assets.icons`, its checks, `identity.short`, and `portalr brand icons` with resvg.
3. [x] The guides: adding the portal to a phone or a desktop, and a kit's icons.
4. [ ] The service worker and the iPhone hint, with web push (#952).

## Amendment (2026-12-26): without a kit, a page that can't be filled in is served as it was built

The consequence above, that a page with no single `<title>` and `</head>` fails the start for a portal with no kit too, doesn't hold. The check of a generated application found it before this was released: an application made from the template before now would have stopped starting if its page had no head, for something it never asked for. Such a page is served as it was built, and that portal can't be installed. With a kit it still fails the start, as its name and look would be missing from the page.
