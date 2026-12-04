# Decisions

One file per decision, so two branches never change the same file. Read the titles with `ls docs/decisions`, and
open a file only when it bears on your work.

- **What goes in:** a choice that constrains someone else, or reverses a direction. Not every choice: details
  belong in the code or the docs.
- **Name:** `YYYY-MM-DD-HHMM-short-slug.md`, the wall-clock time of the decision, so the folder sorts by time.
- **Body:** a title that states the decision, at most two sentences, then who decided and when.
- **Replaced:** don't rewrite a decision. Write the new one with a line `Replaces: <old file>`, and add
  `Replaced by: <new file>` as the last line of the old one. A file without that line still holds.
