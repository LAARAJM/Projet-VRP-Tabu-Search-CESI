"""Display checked benchmark results in one terminal table."""

from collections import Counter
import math
import os
import shutil
import statistics
import sys
import textwrap


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def _passed(record):
    return (record.get("validation") or {}).get("valid") is True


def _table(rows, gaps, color, target, width):
    headers = ["Dataset", "Experiment", "Reference\ndistance", "Experiment\ndistance", "Gap", "Checks\npassed"]
    widths = [max(*(len(part) for part in header.splitlines()), *(len(row[i]) for row in rows))
              for i, header in enumerate(headers)]
    while sum(widths) + 19 > width:
        flexible = [i for i, minimum in ((0, 7), (1, 10)) if widths[i] > minimum]
        if not flexible:
            break  # Keep one table; small terminals can scroll horizontally.
        widths[max(flexible, key=widths.__getitem__)] -= 1

    def border(left, middle, right):
        return left + middle.join("─" * (size + 2) for size in widths) + right

    def cells(row, gap=None):
        wrapped = [[line for part in value.splitlines() for line in textwrap.wrap(
            part, size, break_on_hyphens=False)] or [""] for value, size in zip(row, widths)]
        for line in range(max(map(len, wrapped))):
            values = []
            for column, (parts, size) in enumerate(zip(wrapped, widths)):
                value = parts[line] if line < len(parts) else ""
                value = value.ljust(size) if column < 2 else value.rjust(size)
                if color and column == 4 and line == 0 and gap is not None:
                    shade = 32 if gap <= 0 else 33 if gap <= target else 31
                    value = f"\033[{shade}m{value}\033[0m"
                values.append(value)
            yield "│ " + " │ ".join(values) + " │"

    lines = [border("┌", "┬", "┐"), *cells(headers), border("├", "┼", "┤")]
    for row, gap in zip(rows, gaps):
        lines.extend(cells(row, gap))
    return [*lines, border("└", "┴", "┘")]


def show_results(records, *, color=None, target=7.0):
    """Use scored runs for distances, and actual verifier outcomes for checks."""
    if not math.isfinite(target) or target < 0:
        raise ValueError("The gap target must be finite and nonnegative")
    if not records:
        return "EXPERIMENT RESULTS\n\nNo runs to display.\n"
    if color is None:
        color = sys.stdout.isatty() and "NO_COLOR" not in os.environ and os.environ.get("TERM") != "dumb"
    width = max(70, shutil.get_terminal_size((80, 24)).columns)
    groups = {}
    for record in records:
        groups.setdefault((record["instance_id"], record["experiment_id"]), []).append(record)
    rows, gaps, outcomes = [], [], []
    names = {"invalid": "failed checks", "over_budget": "over budget", "timeout": "timeout",
             "no_feasible_solution_found": "no solution", "error": "error"}
    for (instance, experiment), group in groups.items():
        scored = [row for row in group if row["status"] == "feasible" and _passed(row)
                  and _number(row.get("total_distance"))]
        references = {ref["total_distance"] for row in group if (ref := row.get("reference"))
                      and ref.get("valid") and _number(ref.get("total_distance"))}
        reference = next(iter(references)) if len(references) == 1 else None
        costs = [row["total_distance"] for row in scored]
        comparable = costs and reference is not None and reference > 0 and all(
            (ref := row.get("reference")) and ref.get("valid")
            and ref.get("total_distance") == reference for row in scored)
        gap = statistics.median(100 * (cost - reference) / reference for cost in costs) if comparable else None
        rows.append([
            " ".join(str(instance).split()), " ".join(str(experiment).split()),
            f"{reference:,.2f}" if reference is not None else "varies" if references else "—",
            f"{statistics.median(costs):,.2f}" if costs else "—",
            (f"{gap:+.2f}%" if gap else "0.00%") if gap is not None else "—",
            f"{sum(_passed(row) for row in group)}/{len(group)}",
        ])
        gaps.append(gap)
        failures = Counter(row["status"] for row in group if row["status"] != "feasible")
        if failures:
            detail = ", ".join(f"{count} {names.get(status, status.replace('_', ' '))}"
                               for status, count in failures.items())
            outcomes.append(f"{instance} / {experiment}: {detail}.")
    lines = ["EXPERIMENT RESULTS", "", *_table(rows, gaps, color, target, width), ""]
    notes = ["Distances and gaps are medians of valid, on-budget runs; — means unavailable.",
             "Checks passed = verifier passes / attempts. Missing results have no check.",
             f"Gap: green ≤0%; yellow >0–{target:g}%; red >{target:g}% (working target).",
             "Reference sources and full routes: saved JSON results."]
    if outcomes:
        notes.append("Run outcomes: " + " ".join(outcomes))
    for note in notes:
        lines.extend(textwrap.wrap(note, width, break_on_hyphens=False))
    return "\n".join(lines) + "\n"
