"""Process all downloaded data: clean, combine, enrich, and calculate metrics.

This orchestrates the full data processing pipeline:
1. Clean depth charts (split legacy vs modern schema)
2. Combine GM data (merge executive CSVs)
3. Generate yamplayer_id (universal player IDs)
4. Calculate YAS (Yampylytics Athletic Score)
5. Process Madden ratings (link to yamplayer_id, fill every roster season), if downloaded
"""
import argparse
from pathlib import Path
from gridiron_yampylytics.processors.madden import process_madden
from gridiron_yampylytics.scripts import (
    build_draft_gms,
    clean_depth_charts,
    combine_gm_data,
    generate_yamplayer_id,
    calculate_yas,
)


def main() -> None:
    """Run the complete data processing pipeline."""
    parser = argparse.ArgumentParser(
        description="Process all downloaded data through the complete pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument(
        '--include-large',
        action='store_true',
        help='Include large datasets like pbp in yamplayer_id processing'
    )
    parser.add_argument(
        '--gm',
        action='store_true',
        help='Process GM/executive data'
    )
    parser.add_argument(
        '--no-gm',
        action='store_true',
        help='Skip GM/executive data processing'
    )
    args = parser.parse_args()

    # Determine whether to process GM data
    if args.gm:
        process_gm = True
    elif args.no_gm:
        process_gm = False
    else:
        process_gm = True  # Default: process GM data if available

    print("=" * 80)
    print("DATA PROCESSING PIPELINE")
    print("=" * 80)
    print()

    # Step 1: Clean depth charts
    print("[1/5] Cleaning depth charts...")
    clean_depth_charts.main()
    print()

    # Step 2: Combine GM data (if requested)
    if process_gm:
        print("[2/5] Combining GM data...")
        combine_gm_data.main()
        print()
        build_draft_gms.main()  # Depends on gm_tenures.csv, so it runs right after
        print()
    else:
        print("[2/5] Skipping GM data (--no-gm flag)")
        print()

    # Step 3: Generate yamplayer_id
    print("[3/5] Generating yamplayer_id...")
    # Pass args to the function if needed
    import sys
    original_argv = sys.argv.copy()
    try:
        sys.argv = ['generate_yamplayer_id']
        if args.include_large:
            sys.argv.append('--all_datasets')
        generate_yamplayer_id.main()
    finally:
        sys.argv = original_argv
    print()

    # Step 4: Calculate YAS
    print("[4/5] Calculating YAS...")
    calculate_yas.main()
    print()

    # Step 5: Madden ratings (needs the hydrated rosters from step 3; skipped until downloaded)
    print("[5/5] Processing Madden ratings...")
    if any((Path('data') / 'madden' / 'raw').glob('*/*.xls*')):
        process_madden()
    else:
        print("  Skipped: no spreadsheets in data/madden/raw (run `uv run download-madden` once)")
    print()

    print("=" * 80)
    print("✅ PIPELINE COMPLETE")
    print("=" * 80)


if __name__ == "__main__":
    main()
