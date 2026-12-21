"""CLI wrapper for downloading season Approximate Value (AV) files.

For programmatic use:

    from gridiron_yampylytics.loaders.pfr_av import download_pfr_av
    result = download_pfr_av()

Usage:
    uv run download-pfr-av            # theedgepredictor's 2000-2024 files (skips files already on disk)

Seasons from 2025 on are exported by hand from PFR: see loaders/pfr_av.py.
"""
import sys
from gridiron_yampylytics.loaders.pfr_av import download_pfr_av


def main() -> None:
    """CLI entry point for downloading season AV files."""
    sys.stdout.reconfigure(encoding='utf-8')
    result = download_pfr_av()
    print(f"Downloaded {result['downloaded']} files, {result['skipped']} already on disk ({result['raw_dir']})")


if __name__ == "__main__":
    main()
