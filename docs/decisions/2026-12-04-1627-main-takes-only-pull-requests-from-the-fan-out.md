# From the fan-out, main takes only pull requests

Alex pushes straight to `main` while he works alone, and his last step before the team fans out is to turn on the rule in `.github/rulesets/main.json`: no direct pushes, and a pull request merges once CI's `check` job passes, with no approval needed. GitHub refuses that rule on a private repo on the free plan, so until the repo is public or the plan changes it is held by the guard hooks and by agreement.

Alex, 4 Dec 2026, 16:27.
