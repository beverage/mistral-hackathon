"""A proposal as a card in the terminal: what hack/decide.py prints, and the fallback for the approval console.

It shows what the console would, from the same stored rows and nothing else: the day's price forecast as a
median in its q10 to q90 band, the proposed action's two windows under their hours, every action of the list
with its charge and sell times and its euros in the low, median and high case, the critic's verdict and the
planner's reason.

Pure text: render() returns a string and reads no database. Times are on the battery's clock (Berlin), money is
euros without cents, prices are EUR/MWh. Colour is optional and every colour is read from brand/tokens.css, with
the meanings of .claude/skills/brand-ui/SKILL.md: the accent for the median and CHARGE, the text colour for
SELL, good and bad for euros earned and lost, warn for the critic's flag.
"""
import re
import textwrap
from datetime import date, datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from hack import battery

TOKENS = Path(__file__).resolve().parent.parent / "brand" / "tokens.css"
ROWS = 8  # the chart's height in lines; the median is drawn in half lines
PER_COLUMN = 2  # quarter-hours in a column: 48 columns on an ordinary day
MARGIN = 8  # characters before the chart's first column: the price and the axis
LABEL = 10  # the width of a field's label, such as "CRITIC"
CLOCK = 13  # the width of a window in the table, such as "13:00-15:00", and the gap after it
WIDTH = 96
CHARGE_MARK, SELL_MARK = "▓", "█"


def palette() -> dict[str, tuple[int, int, int]]:
    """Token name -> red, green, blue, for the tokens that are plain colours."""
    found = re.findall(r"--brand-([a-z]+):\s*#([0-9a-f]{6})", TOKENS.read_text(), flags=re.IGNORECASE)
    return {name: tuple(int(value[n:n + 2], 16) for n in (0, 2, 4)) for name, value in found}


def painter(colour: bool):
    """paint(text, fg, bg, bold): the text in the brand's colours, or as it is when `colour` is off."""
    colours = palette() if colour else {}

    def paint(text: str, fg: str = "", bg: str = "", bold: bool = False) -> str:
        if not colours:
            return text
        codes = ["1"] if bold else []
        codes += [f"{layer};2;{';'.join(map(str, colours[name]))}" for layer, name in ((38, fg), (48, bg)) if name]
        return f"\x1b[{';'.join(codes)}m{text}\x1b[0m" if codes else text

    return paint


def fits(shown: dict) -> bool:
    """Whether a stored forecast has what the card draws. One from before the battery, or the Rhine's, has not."""
    return bool(shown.get("steps")) and bool(shown.get("actions"))


def euros(value: float) -> str:
    whole = round(value)
    return f"-€{-whole:,}" if whole < 0 else f"€{whole:,}"


def clock(model: dict, opens: str) -> str:
    """A window on the battery's clock, from when it opens to when it closes: "13:00-15:00"."""
    length = battery.window_steps(model["battery"]) * battery.STEP
    closes = datetime.combine(date.min, time.fromisoformat(opens)) + length
    return f"{opens}-{closes:%H:%M}"


def columns(steps: list[dict], zone: str) -> list[dict]:
    """The day in columns of PER_COLUMN quarter-hours: the local time each opens at, the UTC times it covers as
    the store writes them, and the mean of its median, q10 and q90."""
    local, out = ZoneInfo(zone), []
    for first in range(0, len(steps), PER_COLUMN):
        group = steps[first:first + PER_COLUMN]
        opens = datetime.fromisoformat(group[0]["ts"]).replace(tzinfo=timezone.utc).astimezone(local)
        out.append({"at": opens, "covers": {step["ts"] for step in group},
                    **{key: sum(step[key] for step in group) / len(group) for key in ("median", "q10", "q90")}})
    return out


def chart(steps: list[dict], zone: str, paint=painter(False)) -> list[str]:
    """ROWS lines of chart, dearest on top, then the axis and the hours under it.

    Each column is its q10 to q90 band as shade, with the median drawn over it as a half block. The scale runs
    from the day's lowest q10 to its highest q90, and both are written on the axis."""
    cols = columns(steps, zone)
    low, high = min(col["q10"] for col in cols), max(col["q90"] for col in cols)
    span = (high - low) or 1.0

    def level(value: float, levels: int) -> int:
        return min(levels - 1, int((value - low) / span * levels))

    lines = []
    for row in reversed(range(ROWS)):
        cells = []
        for col in cols:
            half = level(col["median"], 2 * ROWS)
            if half // 2 == row:
                cells.append(paint("▀" if half % 2 else "▄", "accent"))
            elif level(col["q10"], ROWS) <= row <= level(col["q90"], ROWS):
                cells.append(paint("░", "accent"))
            else:
                cells.append(" ")
        price = f"{high:,.0f}" if row == ROWS - 1 else f"{low:,.0f}" if row == 0 else ""
        lines.append(paint(f"{price:>{MARGIN - 2}} {'┤' if price else '│'}", "muted") + "".join(cells))
    hours = [" "] * (len(cols) + 2)
    for n, col in enumerate(cols):
        if col["at"].hour % 6 == 0 and col["at"].minute == 0:
            hours[n:n + 2] = f"{col['at'].hour:02d}"
    hours[len(cols):] = "24"
    lines.append(paint(" " * (MARGIN - 1) + "└" + "─" * len(cols), "muted"))
    lines.append(paint(" " * MARGIN + "".join(hours), "muted"))
    return lines


def windows(model: dict, action_id: str, steps: list[dict], paint=painter(False)) -> str:
    """One line to go under the chart: the action's charge window and its discharge window, under their hours.
    Blank for `hold`, and for an action the list no longer has."""
    cols = columns(steps, model["battery"]["zone"])
    action = next((action for action in model["action"] if action["id"] == action_id), {})
    marks = {}
    for key, mark, colour in (("charge", CHARGE_MARK, "accent"), ("discharge", SELL_MARK, "text")):
        if key in action:
            opened = battery.window(cols[0]["at"].date(), action[key], model["battery"])
            during = {f"{at:%Y-%m-%d %H:%M:%S}" for at in opened}
            marks.update({n: paint(mark, colour) for n, col in enumerate(cols) if col["covers"] & during})
    return " " * MARGIN + "".join(marks.get(n, " ") for n in range(len(cols)))


def field(label: str, text: str, paint, lead: str = "", painted: str = "") -> list[str]:
    """A labelled paragraph, wrapped under itself. `lead` opens its first line, and `painted` is the same words
    in colour."""
    wrapped = textwrap.wrap(lead + text, WIDTH - LABEL) or [""]
    wrapped[0] = (painted or lead) + wrapped[0][len(lead):]
    return [paint(f"{label:<{LABEL}}", "muted") + wrapped[0]] + [" " * LABEL + line for line in wrapped[1:]]


def outcome(proposal: dict, paint=painter(False)) -> list[str]:
    """Who decided and when, and what the dry run logged. Nothing while the proposal is pending."""
    lines, decision = [], proposal["decision"]
    if decision:
        note = f" ({decision['note']})" if decision["note"] else ""
        lines += field("DECISION", f"{decision['decision']} by {decision['decided_by']} at "
                                   f"{str(decision['decided_at'])[:19]} UTC{note}", paint)
    if proposal["execution"]:
        lines += field("LOGGED", proposal["execution"]["message"], paint)
    return lines


def render(proposal: dict, shown: dict, colour: bool = False) -> str:
    """The card for one proposal and the forecast it was made on (`shown`, as tools.get_forecast stored it)."""
    paint, model = painter(colour), battery.load()
    zone, steps = model["battery"]["zone"], shown["steps"]
    by_id = {action["id"]: action for action in shown["actions"]}
    proposed = by_id.get(proposal["action_id"], {})
    plan = next((action for action in model["action"] if action["id"] == proposal["action_id"]), {})
    day = columns(steps, zone)[0]["at"]

    def tag(text: str, fg: str, bg: str = "") -> str:
        """A filled tag in colour, with a space either side; the bare words without."""
        return paint(f" {text} " if colour and bg else text, fg, bg, bold=True)

    lines = [paint("THE PROPOSAL  ", "muted") + paint(proposal["proposal_id"], bold=True) + f"  {proposal['status']}",
             paint(f"{proposal['series']}, delivery {day:%a} {day.day} {day:%b %Y}, {zone} time", "muted"), ""]

    headline = [paint(proposal["action_id"], bold=True)]
    if "charge" in plan:
        headline += [tag(f"CHARGE {plan['charge']}", "bg", "accent"), tag(f"SELL {plan['discharge']}", "bg", "text")]
    if proposed:
        earns = paint(euros(proposed["median"]), "bad" if round(proposed["median"]) < 0 else "good", bold=True)
        headline.append(f"{earns} in the median case")
    lines += ["  ".join(headline), proposed.get("description", "This action is no longer in the list."), ""]

    lines.append(paint("EUR/MWH, FORECAST: THE MEDIAN IN ITS Q10 TO Q90 BAND", "muted"))
    lines += chart(steps, zone, paint)
    legend = paint(f"   {CHARGE_MARK} charge  {SELL_MARK} sell", "muted") if "charge" in plan else ""
    lines += [windows(model, proposal["action_id"], steps, paint) + legend, ""]

    name = max(len(action_id) for action_id in by_id) + 2
    listed = {action["id"]: action for action in model["action"]}  # today's list: it has the windows
    lines.append(paint(f"  {'ACTION':<{name}}{'CHARGE':<{CLOCK}}{'SELL':<{CLOCK}}{'LOW':>10}{'MEDIAN':>10}{'HIGH':>10}",
                       "muted"))
    for action_id, action in by_id.items():
        mine, opens = action_id == proposal["action_id"], listed.get(action_id, {})
        times = "".join(paint(f"{clock(model, opens[key]) if key in opens else '':<{CLOCK}}", colour, bold=mine)
                        for key, colour in (("charge", "accent"), ("discharge", "")))
        cells = "".join(paint(f"{euros(action[case]):>10}", "bad" if round(action[case]) < 0 else "", bold=mine)
                        for case in ("low", "median", "high"))
        lines.append(("▸ " if mine else "  ") + paint(f"{action_id:<{name}}", bold=mine) + times + cells)
    lines.append("")

    review = proposal["review"]
    if not review:
        lines += field("CRITIC", "", paint, "no review yet", paint("no review yet", "muted"))
    elif review["verdict"] == "concern":
        lines += field("CRITIC", review["note"], paint, "flagged  ", tag("flagged", "bg", "warn") + "  ")
    else:
        lines += field("CRITIC", review["note"], paint, "passes  ", tag("passes", "good") + "  ")
    lines += field("PLANNER", proposal["reason"], paint)
    lines.append(" " * LABEL + paint(f"{proposal['proposed_by']}, {str(proposal['created_at'])[:19]} UTC", "muted"))
    return "\n".join(lines + outcome(proposal, paint))
