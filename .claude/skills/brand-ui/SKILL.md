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

The look follows the Vantage material of Hallmark (github.com/Nutlope/hallmark): a blue-black ground, steel-grey
ink, Geologica at a light weight with its corners sharpened, hairline frames drawn only at their corners, flat
depth with no shadows, and **one lime signal** for what is found, live or primary. It is instrument-quiet: not a
neon page, not a dashboard of glowing tiles.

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
| `--brand-accent` (lime) | What is found, live or primary: Approve, links, the forecast's median line, Charge, the cheapest quarter-hour | Money, a heading, a fill larger than a pill |
| `--brand-band` (steel) | The q10 to q90 band, under the median | Anything else |
| `--brand-good` | Euros earned; the critic passes | Decoration |
| `--brand-warn` (orange) | Flagged by the critic | SELL, or a loss |
| `--brand-bad` (red) | Euros lost or left on the table | SELL |
| `--brand-text` | Body text; SELL, as a filled tag | A state or a verdict |
| `--brand-muted` | Labels, axes, notes | Body text |

**The known-prices ramp is steel, one hue.** Five steps from dark steel (cheap) to pale ink (dear), mixes of
border, muted and text (the `--ramp-*` variables in `brand/preview.html`). Only lime is added: on the cheapest
quarter-hour, the found point. No red or orange on the prices: those keep the meanings in the table.

## Elements

Each is in `brand/preview.html`; copy its markup and classes.

- **Type:** Geologica only. Titles weight 300 with `font-variation-settings: "SHRP" 100`, letter-spacing
  -0.035em, line-height 1, sentence case. Body weight 300, `"SHRP" 0`, 17px. Small titles and figures 400.
  **Never uppercase, never tracked capitals, never monospace.**
- **Header:** an index label (`03 / The proposal`), then one title. Labels are 13px, weight 400, sentence case,
  muted. The logo (`brand/logo.svg`: the cheap block in lime, then four steel blocks) sits top right.
- **Frames:** a hairline box drawn only at its four corners (the `.ticks` class, 10px ticks), around a chart, a
  card or a measured figure. Full hairline boxes only for inputs. No shadows.
- **Figures:** a row of measured values (`.figures`), each a label over a figure in 400 with its unit a step
  smaller in muted (`742 €/MWh`), split by hairlines.
- **Known prices:** one column per quarter-hour (96 a day), from zero, on the steel ramp; the cheapest in lime.
  At most two callouts: a hairline leader with a 3px dot, the time, the figure and its unit. Hours at 00, 06,
  12, 18, 24.
- **A forecast:** the median as a 2px accent line over the steel band. No columns under it: a forecast is not
  known.
- **Plan windows:** a pill per window, `Charge 13:00` on the accent and `Sell 19:00` on `--brand-text`, text in
  `--brand-bg`. Sell is never orange: orange is the critic's flag, and a flagged card shows both.
- **Proposal card:** surface, corner ticks, radius. Label, critic chip (a dot and its words: passes in good,
  flagged in warn, no review yet in muted), the action id, the windows, the model's reasons in plain text, then
  the euros at statement size in weight 200, the `€` a step smaller and muted, good or bad.
- **Buttons:** pills, 48px tall. Approve filled with the accent, text in `--brand-bg`; Reject a hairline pill.
  A flagged proposal keeps both: the person decides.
- **States in the demo:** nothing pending (a muted, centred line), flagged (a 4px warn left edge), no review yet.
- **Numbers:** `font-variant-numeric: tabular-nums`; euros as `€1,661`, no cents on screen.

## The chat (LibreChat)

Restyle only through a stylesheet that sets LibreChat's own variables from ours (vertical 3's stretch steps in
`docs/spec/verticals/3-loop-and-agents.md`). Never edit `vendor/`. Check it beside `brand/preview.html` in a
fresh browser profile.

## Check

- `uv run pytest tests/test_brand.py` passes.
- `grep -rnE '#[0-9a-fA-F]{3,8}\b|rgb\(' <your files>` finds no colour outside `brand/`.
- With the network off, your page still shows Geologica.
