"""CLI wrapper for draft GM attribution.

This script is a thin wrapper around the build_draft_gms function.
For programmatic use, import and call the function directly:

    from gridiron_yampylytics.processors.draft_gms import build_draft_gms
    result = build_draft_gms()

Usage:
    uv run build-draft-gms

Reads reference/gm_tenures.csv and reference/draft_gm_overrides.csv, writes
reference/draft_gms.csv, and lists any drafts that still need review.
"""
import sys
from gridiron_yampylytics.processors.draft_gms import build_draft_gms


def main() -> None:
    """CLI entry point for building draft GM attribution."""
    sys.stdout.reconfigure(encoding='utf-8')
    build_draft_gms()


if __name__ == "__main__":
    main()
