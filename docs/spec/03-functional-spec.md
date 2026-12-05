# 3. Functional specification

What the system does, seen from the person using it. No technology here.

## The flow
<Numbered steps from the data arriving to the action being recorded.>

## Functions

| # | Function | The person sees | Judging criterion |
| --- | --- | --- | --- |
| F1 | <Forecast> | <the forecast with its uncertainty> | Forecast quality |
| F2 | <Propose one action> | <the action, its reason, the figures it rests on> | Decision and impact |
| F3 | <Review the proposal> | <a second agent's verdict> | Multi-agent design |
| F4 | <Approve or reject> | <a person decides; nothing runs before that> | Decision and impact |
| F5 | <Trace and score> | <every run in Langfuse, with its cost and a score> | Observability |

## The actions
<The fixed catalogue: id, what it means, what it would cost. Dry runs only.>

## What the system never does
<For example: act without a person's approval, send anything outside, use a model other than Timestral to
forecast.>

## The demo, in five minutes
<What is shown, in order.>
