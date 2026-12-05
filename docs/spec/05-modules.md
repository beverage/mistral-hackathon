# 5. Modules

Built in this order. One module is one worktree and one pull request, merged on green CI.

| # | Module | Takes | Gives | Proved by | Who | Time |
| --- | --- | --- | --- | --- | --- | --- |
| M1 | <data loader> | <raw files> | <rows in hack.points> | <test or run> | <name> | <minutes> |
| M2 | <data preparation> | <...> | <...> | <...> | <...> | <...> |
| M3 | <forecast> | <...> | <...> | <...> | <...> | <...> |
| M4 | <agents> | <...> | <...> | <...> | <...> | <...> |
| M5 | <backtest> | <...> | <...> | <...> | <...> | <...> |
| M6 | <demo> | <...> | <...> | <...> | <...> | <...> |

## Dependencies
<Which module waits for which. Modules with no dependency start together.>

## Cut line
<What is dropped first if 16:00 comes too soon.>
