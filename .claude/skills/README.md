# Shared skills

Claude Code loads every `<name>/SKILL.md` here for anyone working in this repo: type `/<name>`, or let the
model pick one from its description. Other agents can read the `SKILL.md` directly.

Copied as they are from upstream, so they can be updated by copying again. Where a skill names another as
`superpowers:<name>`, it means the skill of that name here.

| Skill | Use it for | Source, licence |
| --- | --- | --- |
| `langfuse` | Traces, prompts, datasets and evals in Langfuse | [langfuse/skills](https://github.com/langfuse/skills), MIT |
| `ponytail` | The smallest change that fully solves the task | [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail), MIT |
| `ponytail-review` | Reviewing a change or a branch | same |
| `ponytail-audit` | Auditing the whole repo, one report | same |
| `ponytail-debt` | Listing the `shortcut:` comments left in the code | same |
| `systematic-debugging` | Finding a bug's root cause before fixing it | [obra/superpowers](https://github.com/obra/superpowers), MIT |
| `test-driven-development` | Writing the failing test first | same |
| `verification-before-completion` | Running the check before saying done | same |
| `writing-plans` | Turning a spec into a step-by-step plan | same |
| `grilling` | Stress-testing a plan or an idea by questions | local |
| `domain-modeling` | The glossary and the decision records | local |
| `grill-with-docs` | Both of the above in one go (`/grill-with-docs` only) | local |
| `anatomy` | Isometric, interactive SVG figures that explain an idea as a physical object; A4 PDFs | [wheresryan22/anatomy](https://github.com/wheresryan22/anatomy) at 1482e84, MIT. The built example pages and PDFs are left out: `node examples/<name>/build.mjs` makes them again |

Google's [Elephant-Goldfish Model](https://github.com/google/elephant-goldfish-model) (Apache-2.0) is a plugin,
not a skill folder: `.claude/settings.json` declares its marketplace and enables it, so Claude Code offers to
install it when you trust this folder. Then `/egm:egm-brainstorm`, `/egm:egm-draft` and
`/egm:egm-review docs/spec/<page>.md` write and review the design pages with fresh subagents.
