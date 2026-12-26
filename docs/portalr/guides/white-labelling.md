# White-labelling the portal

A deployment can give portalr its product's look and name with a **brand kit**: a folder holding `brand.json` (the product's names, its words on the sign-in page, and its marks) and two token files, `tokens.light.json` and `tokens.dark.json`, in the W3C Design Tokens format. A kit names only what it changes over portalr's own look. The portal reads and checks the kit as it starts, and won't start with a fault in it ([lattice RFC-0007](../../rfcs/0007-portalr-brand-kits.md), [ADR-0056](../adr/0056-brand-kits-token-layers-loading-and-validation.md), [ADR-0057](../adr/0057-brand-kits-motion-and-tokens-as-the-only-override.md)).

## Start a kit

`portalr` is portalr's command line, installed with it; in an application from stackr's template, run it as `uv run portalr`.

```sh
portalr brand init my-kit
```

`init` starts a kit in a new, or empty, folder, and won't write over anything. By default it copies a plain kit to fill in: placeholder names and a square mark, and no tokens changed. `--from nightshade` or `--from calm` starts from one of portalr's two example kits instead: `nightshade` changes the colours, the light behind the page and the corners, and `calm` changes nearly everything (no glass, no light, no shadows, no motion, a different face), to show how far a kit reaches.

Beside the kit's own files, `init` writes:

- `tokens.reference.json`: portalr's default kit in full, light and dark, to look tokens up by their paths. The portal doesn't read it.
- `NOTICE`: what the kit carries, and under what terms.

## Change it

- **`brand.json`**: `identity.product`, `identity.app` and `identity.admin` are the names the UIs show in the header, the page titles, and the new-version notice; `copy.tagline` and `copy.signIn` are the sign-in page's words. `assets` names the marks, one for each scheme, and the favicon: SVG or PNG files inside the kit.
- **Icons for installing it**: `assets.icons` names four PNGs, so the portal can be added to a phone's home screen or installed on a desktop in the product's own name and look ([ADR-0119](../adr/0119-the-portal-is-installable-from-a-manifest-and-icons-that-come-from-its-brand-kit.md)). A kit without them still serves, but its portal can't be installed: `validate` says so.
- **The token files**: copy a token's path from `tokens.reference.json` and give it a new `$value`. `tokens.dark.json` holds only what differs in the dark scheme from the light one.
- **Faces**: a kit may add its own faces, as WOFF2 files, each with its licence file in the kit. `-apple-system` and `BlinkMacSystemFont`, Apple's own face, may be named in a family without a file, but not as its last name, since no other system has them.

### Icons for installing it

| In `assets.icons` | Pixels | What it is |
|---|---|---|
| `192`, `512` | 192 by 192, 512 by 512 | The icon as it is shown whole, on a home screen, in a launcher or a task switcher. An alpha channel is allowed |
| `maskable` | 512 by 512 | The icon a launcher cuts to its own shape, a circle or a rounded square: filled to its edges, with the mark inside the central circle of 80% of its side (the safe zone). No alpha channel |
| `apple` | 180 by 180 | What an iPhone puts on its home screen, which it fills black wherever it is clear: opaque, and no alpha channel |

Each is a PNG of 8 bits to a channel and at most 256 KB, at the size it is named for; `validate` checks all of it, and `brand.json` names all four or none. The manifest is the portal's own, in the names, the paper colour and the icons of the kit: `identity.app` and `identity.admin` for the two UIs, and `copy.tagline` as its description.

A home screen has room for about 12 characters under an icon. `identity.short`, at most 12 characters, is what the app is called there, and iOS's title for it. Without it, the app's name is cut to 12 characters between words. Admin's is its own name, cut the same way, unless that is the app's too (a product called "Your product" and "Your product admin" would have two icons both named "Your product"), and then admin is "Admin".

`portalr brand icons my-kit` draws all four from the kit's light mark, centred on the kit's light paper, with [resvg](https://github.com/linebender/resvg): the mark at 0.7 of the icon's side, and for the maskable icon inside its safe zone. It writes them under `assets/` and into `brand.json`, over any it names, so run it again after the mark changes. Any mark the loader accepts is drawn, curves and strokes included, as `calm`'s and `nightshade`'s are. The mark must have a `viewBox`. The command needs portalr's `icons` extra, which brings resvg (`pip install 'portalr[icons]'`); a running portal never imports it, so a kit with its icons already drawn needs nothing. The mark passes the same checks as every SVG of a kit before it is drawn, so one that links a file or holds a script is refused, as it would be by `validate`. portalr's own icons are drawn the same way, from its marks, by `moon run portalr:brand`.

### Glass and light

portalr's own look is glass over a coloured light ([ADR-0103](../adr/0103-the-portal-is-glass-over-a-coloured-light-with-round-shapes.md)). These tokens shape it:

| Token | What it is | To turn it off |
|---|---|---|
| `color.light.1`, `.2`, `.3` | The three bars of light behind the page: one from its top left, one down its right side, and one across both | |
| `light.strength` | How strong they are, from 0 to 1 | `0` |
| `glass.fill`, `glass.thick` | How much of the surface's colour glass has: over the light alone, and where the page's words pass beneath it (0.6 or more) | `1` |
| `glass.card` | The same for a card, which has no blur | `1` |
| `glass.blur`, `glass.saturate` | What the glass does to what is behind it: up to 40px, and up to 2 | `0px`, `1` |
| `color.rim` | The lit line around a card or a piece of glass | A clear colour |
| `color.accent-fill` | What a primary button is filled with, with `color.on-accent` written on it | `{color.accent}` |

A kit that sets `color.accent` has no light until it names one, since the default's is the colours of portalr's own mark, and its accent is its fill until it says otherwise.

`validate` reads every word over the light at its strongest, on the page, on a card and on glass. If it says a colour is under its floor there, lower `light.strength`, or choose lights nearer the paper.

### A kit from an earlier version

`version` in `brand.json` is the version of the token inventory the kit was written against. This portal reads versions 1 and 2. A version 1 kit still loads: it keeps every colour, corner and shadow it names, and takes portalr's new shapes and glass where it names nothing. To choose those too, set them and change `version` to 2.

## Check it

```sh
portalr brand validate my-kit
```

`validate` runs the portal's own checks and says every fault, one to a line: a token path the inventory hasn't got, a value its type can't take, text and its background under their contrast floor, a light or a glass that takes a word under it, motion outside its bounds, a mark that isn't a plain picture, a name with control characters in it. It reads only plain files of the kit's own: a link, even to another file in the kit, is refused, as the portal refuses it. `--json` says it as one JSON object instead: `ok`, the kit's `name` and `hash`, its `faults` and its `notes`. A note isn't a fault: the kit serves, but a portal without `assets.icons` can't be installed. The text form prints each as a `note:` line. It exits with 0 when the kit is one the portal can serve, 1 when it has faults or can't be read, and 2 when the command line is wrong, so it can run in CI. Text a kit wrote is escaped before it is printed, so a hostile kit can't forge a line of the log.

## Serve it

Pass the kit's folder to the router's site: `Site(..., brand=Path("my-kit"))` ([getting started](../getting-started.md#configjson)). In an application from stackr's template with the portal, `make brand` starts a kit in `brand/kit` (`make brand BRAND_FROM=nightshade` starts from an example), and checks it once it's there; set `PORTAL_BRAND_DIR=brand/kit` in `.env` to serve it. In the image the path is read under `/` (`brand/kit` is `/brand/kit`), so a kit the image serves lives in `brand/`. The image carries a copy of `brand/`, so `make up` and a single host serve the kit the image was built with: a changed kit needs a new image (`make up` builds one). Outside the template, a changed kit is rolled out by restarting the application.

## Not yet

- `portalr brand preview`, a page of every component and the motion playground against a kit, in both schemes: when it comes, a page run from a checkout of lattice, not part of the installed package.
- The pinned chrome tokens, so the skip link and a mini app's chrome still read the kit's roles.
- An `oklch()` colour, presets, and a kit per tenant: the full list is [RFC-0007's "Not yet"](../../rfcs/0007-portalr-brand-kits.md).
