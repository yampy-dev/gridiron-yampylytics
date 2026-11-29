"""CLI wrapper for downloading Madden ratings.

For programmatic use:

    from gridiron_yampylytics.loaders.madden import download_madden
    result = download_madden()

Usage:
    uv run download-madden            # download launch ratings (skips files already on disk)
    uv run download-madden --list     # show each edition's spreadsheets without downloading

A full first run is about 300 small files with a pause between each (~15 minutes).
"""
import argparse
import sys
from gridiron_yampylytics.loaders.madden import download_madden


def main() -> None:
    """CLI entry point for downloading Madden ratings."""
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description="Download EA Madden launch ratings from maddenratings.net")
    parser.add_argument('--list', action='store_true', help="Only list each edition's spreadsheets")
    parser.add_argument('--all-files', action='store_true', help="Download every spreadsheet, not just launch ratings")
    parser.add_argument('--delay', type=float, default=3.0, help="Seconds to wait between requests")
    args = parser.parse_args()
    result = download_madden(list_only=args.list, all_files=args.all_files, delay=args.delay)
    if not args.list:
        print(f"\nDownloaded {result['downloaded']} files, {result['skipped']} already on disk ({result['raw_dir']})")


if __name__ == "__main__":
    main()
