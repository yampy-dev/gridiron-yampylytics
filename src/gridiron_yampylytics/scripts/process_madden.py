"""CLI wrapper for processing Madden ratings.

For programmatic use:

    from gridiron_yampylytics.processors.madden import process_madden
    result = process_madden()

Usage:
    uv run process-madden

Combines the downloaded spreadsheets, links each row to yamplayer_id, and gives every roster
player-season a standardized rating. Run after generate-yamplayer-id (it reads the hydrated
rosters); create-duckdb-tables then loads the results into the madden schema.
"""
import sys
from gridiron_yampylytics.processors.madden import process_madden


def main() -> None:
    """CLI entry point for processing Madden ratings."""
    sys.stdout.reconfigure(encoding='utf-8')
    process_madden()


if __name__ == "__main__":
    main()
