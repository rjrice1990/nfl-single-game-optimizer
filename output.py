"""Generate FanDuel upload CSV from optimized lineups."""

import csv
from typing import List
from parser import EntryRow
from optimizer import Lineup


def write_output(
    lineups: List[Lineup],
    entry_rows: List[EntryRow],
    output_path: str,
) -> None:
    """
    Write optimized lineups to a FanDuel upload CSV.

    The output matches FanDuel's expected format:
    - entry_id, contest_id, contest_name, entry_fee, MVP, FLEX x5
    - Player slots filled with FanDuel Player IDs (e.g. "126046-129458")

    If fewer lineups than entries: first N entries get unique lineups,
    remaining entries get the best lineup repeated.
    If more lineups than entries: only first N lineups are used.

    Args:
        lineups: Optimized Lineup objects from the optimizer.
        entry_rows: Entry rows parsed from the original CSV.
        output_path: Path to write the output CSV.
    """
    if not lineups:
        print("  No lineups to write.")
        return

    if len(lineups) > len(entry_rows):
        print(f"  Warning: {len(lineups)} lineups but only {len(entry_rows)} entries. "
              f"Using first {len(entry_rows)} lineups.")
        lineups = lineups[: len(entry_rows)]

    rows = []

    # Header
    header = [
        "entry_id", "contest_id", "contest_name", "entry_fee",
        "MVP - 1.5X Points", "AnyFLEX", "AnyFLEX", "AnyFLEX", "AnyFLEX", "AnyFLEX",
    ]
    rows.append(header)

    # Fill entries with lineups
    for i, entry in enumerate(entry_rows):
        if i < len(lineups):
            lineup = lineups[i]
        else:
            # Repeat the best (first) lineup for remaining entries
            lineup = lineups[0]

        row = [
            entry.entry_id,
            entry.contest_id,
            entry.contest_name,
            entry.entry_fee,
            lineup.mvp.fd_id,  # MVP slot -- just the Player ID
        ]
        # 5 FLEX slots
        for flex_player in lineup.flex:
            row.append(flex_player.fd_id)

        rows.append(row)

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, quoting=csv.QUOTE_ALL)
        writer.writerows(rows)

    print(f"\n  Output written to: {output_path}")
    print(f"  {min(len(lineups), len(entry_rows))} unique lineups across {len(entry_rows)} entries")
