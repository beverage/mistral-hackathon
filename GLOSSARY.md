# Battery planning on day-ahead prices

The words the team uses for forecasting day-ahead electricity prices and proposing what a battery does with them.
One meaning each, so that the verticals and the euro table mean the same thing.

## Language

**Zone**:
A market area with a single day-ahead price, such as Germany-Luxembourg or France.
_Avoid_: country, region, market

**Action**:
What the battery does on one day: one charge window and one later discharge window, or nothing. It is always
picked from the fixed list.
_Avoid_: plan, schedule, strategy

**Policy**:
A rule that picks an **Action** for every day. Naive, forecast-only, the agent and perfect hindsight are policies.
_Avoid_: plan, strategy, scenario
