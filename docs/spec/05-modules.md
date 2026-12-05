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

```mermaid
flowchart LR
  M1["M1 loader"] --> M2["M2 preparation"] --> M3["M3 forecast"] --> M4["M4 agents"] --> M6["M6 demo"]
  M3 --> M5["M5 backtest"] --> M6
```

```mermaid
gantt
  title TODO: Saturday 5 December, to the 16:00 stop
  dateFormat HH:mm
  axisFormat %H:%M
  section Data
  M1 loader      :m1, 11:45, 30m
  M2 preparation :m2, after m1, 45m
  section Model
  M3 forecast    :m3, after m2, 45m
  M4 agents      :m4, after m3, 60m
  M5 backtest    :m5, after m3, 60m
  section Show
  M6 demo        :m6, after m4, 30m
  Submit         :milestone, 16:00, 0m
```

## Cut line
<What is dropped first if 16:00 comes too soon.>
