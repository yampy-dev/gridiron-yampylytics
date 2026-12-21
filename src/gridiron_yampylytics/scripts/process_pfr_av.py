"""CLI wrapper for building the season Approximate Value (AV) table.

For programmatic use:

    from gridiron_yampylytics.processors.pfr_av import process_pfr_av
    result = process_pfr_av()

Usage:
    uv run process-pfr-av

Combines nflverse's pfr_rosters, theedgepredictor's files and hand-exported PFR rosters into one
season AV table linked to yamplayer_id. Run after generate-yamplayer-id (it reads the hydrated
CSVs); create-duckdb-tables then loads it as pfr.season_av.
"""
import sys
from gridiron_yampylytics.processors.pfr_av import process_pfr_av


def main() -> None:
    """CLI entry point for building the season AV table."""
    sys.stdout.reconfigure(encoding='utf-8')
    result = process_pfr_av()
    first, last = result['seasons'][0], result['seasons'][-1]
    print(f"\n{result['rows']} rows, seasons {first}-{last}, {result['unmatched']} unlinked")


if __name__ == "__main__":
    main()
