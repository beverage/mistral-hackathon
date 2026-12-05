---
name: brand-ui
description: >-
  The team's one look and its shared UI elements, from brand/. Use before building or restyling anything a person
  sees: the approval console (hack/console.py), the chat's restyle (LibreChat), the deck, the video's cards, a
  chart of prices or of a forecast, a proposal card, a button, an empty or flagged state.
---

# brand-ui

The console, the chat, the deck and the video look like one product. Everything comes from `brand/` (seam 6 in
`docs/spec/verticals/README.md`), which is vertical 5's (Vasiliki's). Open `brand/preview.html` in a browser
first: it is the reference for every element below, built only from the tokens.

## Rules

1. **Every colour, the font and the radius come from `brand/tokens.css`**, as `var(--brand-*)`. No hex, rgb or
   named colour in your own files. A colour you need that is not a token is a mix of two tokens
   (`color-mix(in srgb, var(--brand-good), var(--brand-warn))`), or a question for vertical 5.
2. **Link both stylesheets, served from our own folder:** `brand/fonts.css`, then `brand/tokens.css`. Nothing
   from a CDN: the venue's network must not change how the demo looks. The console serves `brand/` at `/brand/`.
3. **Do not edit `brand/`.** Ask vertical 5. The 12 variable names are fixed by seam 6.
4. **One theme, dark.** No light mode, no theme switch.
5. **Real data only.** A placeholder value on screen says it is one.

## Meanings

| Token | Means | Never use it for |
| --- | --- | --- |
| `--brand-accent` (orange) | Buttons, links, the forecast's median line, CHARGE | Money |
| `--brand-band` | The q10 to q90 band, under the median | Anything else |
| `--brand-good` | Euros earned; the critic passes | Decoration |
| `--brand-warn` (pale amber) | Flagged by the critic | SELL, or a loss |
| `--brand-bad` (red) | Euros lost or left on the table | SELL |
| `--brand-text` | Body text; SELL, as a filled tag | A state or a verdict |
| `--brand-muted` | Labels, axes, notes | Body text |

**One exception: the known-prices ramp.** Its five steps (below) reuse accent, good, warn and bad to mean cheap
to dear, and nothing else. Read beside its hours axis, a red column is a dear quarter-hour, not a loss. Outside
that chart, the colours keep the meanings in the table.

## Elements

Each is in `brand/preview.html`; copy its markup and classes.

- **Header:** an index label (`03 / THE PROPOSAL`), then one title in 800. Labels are 13px, weight 500,
  uppercase, letter-spacing 0.12em, muted. The logo (`brand/logo.svg`, five blocks) sits top right.
- **Known prices:** one column per quarter-hour (96 a day), from zero, coloured in five steps from cheap to dear:
  muted, the muted and accent mix, accent, the accent and bad mix, bad. Hours at 00, 06, 12, 18, 24.
- **A forecast:** the median as a 2.5px accent line over the band. No columns under it: a forecast is not known.
- **Plan windows:** a filled tag per window, `CHARGE 13:00` on the accent and `SELL 19:00` on `--brand-text`,
  text in `--brand-bg`. SELL is never orange: orange is the critic's flag, and a flagged card shows both.
- **Proposal card:** surface, 1px border, radius. Label, critic chip (passes in good, flagged in warn, no
  review yet in muted), the action id, the windows, the model's reasons in plain text, then the euros, large
  and in 800, good or bad.
- **Buttons:** Approve filled with the accent, Reject outlined. A flagged proposal keeps both: the person decides.
- **States in the demo:** nothing pending (a muted, centred line), flagged (a 4px warn left edge), no review yet.
- **Numbers:** `font-variant-numeric: tabular-nums`; euros as `€1,661`, no cents on screen.

## The chat (LibreChat)

Restyle only through a stylesheet that sets LibreChat's own variables from ours (vertical 3's stretch steps in
`docs/spec/verticals/3-loop-and-agents.md`). Never edit `vendor/`. Check it beside `brand/preview.html` in a
fresh browser profile.

## Check

- `uv run pytest tests/test_brand.py` passes.
- `grep -rnE '#[0-9a-fA-F]{3,8}\b|rgb\(' <your files>` finds no colour outside `brand/`.
- With the network off, your page still shows Inter.
