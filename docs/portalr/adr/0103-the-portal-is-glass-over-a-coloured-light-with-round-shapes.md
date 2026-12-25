# ADR-0103: The portal is glass over a coloured light, with round shapes

**Status:** Proposed
**Date:** 2026-12-25
**Deciders:** Alex Nodeland
**Amends:** [ADR-0081](0081-plain-a-bright-page-one-colour-and-a-mark-for-what-waits.md) (the bright page, the radii, the message grammar, the tables' rule, the empty state, the typeface), [ADR-0080](0080-ink-on-paper-the-products-visual-language.md) (the paper, the edges), [ADR-0039](0039-elevation-status-colour-states-and-density.md) (elevation), [ADR-0019](0019-the-kits-look.md) (the raised surfaces), [ADR-0056](0056-brand-kits-token-layers-loading-and-validation.md) (the token inventory, now version 2)

## Context

The portal's look was Plain ([ADR-0081](0081-plain-a-bright-page-one-colour-and-a-mark-for-what-waits.md)): white surfaces on a page a step off white, told apart by hairlines, with 6 and 10 pixel corners. The owner found it "clunky" and "too square and just old", and asked for what current software does: glass, blur, pills and round corners, on a desktop and on a phone. They approved a set of drawings, and asked for the glass to be stronger everywhere than the first of them had it.

## Decision

- **A coloured light behind the page.** Three soft bars of light in the colours of portalr's mark (cyan, yellow, magenta), crossing as the mark's do, lie behind every page, fixed as it scrolls. They are three gradients, not a blurred picture, so they cost no download and little to draw. They go in print and under forced colours.
- **Two kinds of glass, and cards.** What floats is glass: it blurs and lifts the colours of what is behind it. Where the page's words pass beneath, it is the thicker (`as-glass-thick`): the bars, menus, dialogs, the composer and the tray over it. Where only the light does, it is the thinner (`as-glass`): the sign-in panel, and the header of a page with no frame. What is part of the page is a card (`as-card`): a thin film of the surface over the light, with a lit rim and a soft shadow, and **no blur**, since a list may hold hundreds of them.
- **The bars float.** The header, the rail and the tab bar stand a few pixels in from the window's edges, with corners all round.
- **Round shapes.** Buttons, fields' tracks, tabs, badges and chips are pills. Containers have corners of 20 pixels, dialogs, the composer and the sign-in page 26, and what sits inside a card 14, so a corner inside a corner keeps its curve.
- **The working colour has a fill of its own.** `color.accent` is still what a link, a focus ring and a current place are drawn in; `color.accent-fill` is what a primary button is filled with. In the dark scheme one violet can't do both: words need a light one, and a button that glows looks wrong with dark words on it. The reader's own words in a chat sit in a bubble of that fill, thinned.
- **The washes are films, not colours.** `--wash` and `--subtle` are mixed over nothing instead of over the paper, so they tint whatever they lie on, glass included.
- **Apple's typeface on Apple's systems, Geist elsewhere.** Neither is a fallback for the other: a Mac and an iPhone set the portal in the face the rest of the system is in, and Windows, Linux and Android download Geist (OFL, upright and italic, 91 KB for Latin and Latin Extended, where Schibsted Grotesk was 140). Code stays in Fragment Mono.

### What a word may rest on

Glass over a coloured light is where contrast is lost, so the brand kit's validator now computes it, for every kit, as it is loaded:

- the text, the quiet text, the working colour and the danger colour at 4.5:1, and the focus ring at 3:1, straight on the light, on a card over it and on each glass over it;
- a control's boundary at 3:1 on a card and on glass;
- each at the light's strongest point, two lights deep, with the glass's lift of the colours, and **no blur assumed**, which is the worst case;
- a share from 0 to 1, a blur of at most 40 pixels, and thick glass at least 0.6 filled, since the page's own words pass beneath it.

A person who asks their system for less transparency gets the plain surface in place of all glass and no light at all. Forced colours do the same.

### What a kit written before this gets

The token inventory is version 2: a `glass` group, `color.light.*` with `light.strength`, `color.rim` and `color.accent-fill`. The portal reads kits of version 1 and 2. A kit names only what it changes, so a version 1 kit takes the new shapes and glass wherever it says nothing. Two of the defaults would not suit it, so a kit that sets `color.accent` gets others unless it says so itself:

- **its accent is its fill,** and what is written on it is what version 1 wrote on it;
- **no light.** The light is portalr's own mark's colours, which are no other product's, and the kit passed its contrast without one.

The two example kits as version 1 shipped them are kept as test fixtures and must load untouched. The examples themselves move to version 2: `nightshade` has a teal light of its own and crisp corners, and `calm` turns the glass and the light off, to show that a kit can.

## Alternatives

| Option | For | Against |
|---|---|---|
| **Light, glass and cards (chosen)** | The look the owner approved; one set of tokens | The contrast has to be computed over a moving background |
| Glass on the bars alone, over the plain page | Less to check | Nothing behind the glass to see, so it reads as grey |
| Blur on every card too | More glass | A blur is redrawn for each card as the page scrolls: a long list drops frames on a phone |
| A picture as the background | Richer | A download on the first page, and a contrast nobody can compute |
| The light for every kit, in the kit's accent | A version 1 kit looks newer | It would change the ground under words the kit's owner had checked |
| Geist everywhere | One face to test | Apple's own looks more at home on Apple's systems, and costs no download there |

## Consequences

- **The composer has no edge at 3:1.** ADR-0081 kept one because a field's boundary may be the only cue that it is a field. The composer is told by its place at the foot, its words "Write to the assistant" and its Send button. Every other field keeps its edge.
- **A table has no strong rule along its top,** a menu no border, and an empty state is a card instead of a dashed box.
- **One blur can't see through another's mask.** An element with a mask, an opacity or a filter cuts what is inside it off from the page behind. So the tray over the composer is itself the glass, and the cards in it are bare. A new masked container that holds glass has to do the same.
- The status red in the dark scheme is unchanged, since a lighter one that would sit better on glass can't be told from the gold without blue cones.
- The first pages grow by about a kilobyte compressed: the app to 210,155 of 212,000 and admin to 228,942 of 230,000.
- Every screenshot baseline and computed-style snapshot moves once.
- On a slow machine the glass is what costs: `prefers-reduced-transparency` turns it off for a person, and `glass.blur` at 0 for a deployment.
