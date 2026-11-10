"""Run the GM draft analysis: set parameters, execute sql/ in order, write output/<label>/.

Usage (from the repo root):
    uv run python analysis/gm_draft/run.py                          # starter seasons → output/starter/
    uv run python analysis/gm_draft/run.py --measure roster         # v1 roster seasons → output/roster/
    uv run python analysis/gm_draft/run.py --label with_ps --include-practice-squad
    uv run python analysis/gm_draft/run.py --label window8 --pick-window 8

Every run writes its settings to run_config.json next to its results, so any output
file can be traced back to exactly how it was produced.
"""
import argparse
import json
import sys
from pathlib import Path
import duckdb

ANALYSIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = ANALYSIS_DIR.parents[1]
DEFAULT_STATUSES = ['ACT', 'RES', 'INA', 'PUP']  # Active, reserve/IR, game-day inactive, PUP


def parse_args() -> argparse.Namespace:
    """Parse command-line settings for a run.

    :return: Parsed arguments
    """
    parser = argparse.ArgumentParser(description="GM draft analysis: seasons with team vs. draft capital")
    parser.add_argument(
        '--measure', choices=['starter', 'roster'], default='starter',
        help="Value per season: starter share from depth charts, or 1 per season on the roster",
    )
    parser.add_argument('--label', default=None, help="Output folder name under output/ (default: the measure)")
    parser.add_argument('--first-draft-year', type=int, default=2000, help="Earliest draft to score")
    parser.add_argument('--last-season', type=int, default=None, help="Latest roster season (default: latest in data)")
    parser.add_argument('--pick-window', type=int, default=6, help="Picks within this many slots are comparable")
    parser.add_argument(
        '--draft-year-window', type=int, default=0, help="Compare to drafts this many years apart (0 = same class)",
    )
    parser.add_argument('--min-weeks', type=int, default=2, help="Weeks on the roster needed for a season to count")
    parser.add_argument('--include-practice-squad', action='store_true', help="Count practice squad (DEV) seasons")
    parser.add_argument('--db', default=str(REPO_ROOT / 'gridiron_yampylytics.db'), help="DuckDB database path")
    return parser.parse_args()


def run_analysis(args: argparse.Namespace) -> Path:
    """Execute every SQL step and export the result tables.

    :param args: Parsed run settings
    :return: Output directory for this run
    """
    con = duckdb.connect(args.db, read_only=True)
    last_season = args.last_season or con.sql("SELECT max(season) FROM nflverse.rosters_weekly").fetchone()[0]
    statuses = DEFAULT_STATUSES + (['DEV'] if args.include_practice_squad else [])
    settings = {
        'first_draft_year': args.first_draft_year, 'last_season': last_season,
        'pick_window': args.pick_window, 'draft_year_window': args.draft_year_window,
        'min_weeks': args.min_weeks, 'counted_statuses': statuses, 'measure': args.measure,
    }
    args.label = args.label or args.measure
    for name, value in settings.items():
        con.execute(f"SET VARIABLE {name} = ?", [value])
    for sql_file in sorted((ANALYSIS_DIR / 'sql').glob('*.sql')):
        print(f"  running {sql_file.name}")
        con.execute(sql_file.read_text(encoding='utf-8'))
    output_dir = ANALYSIS_DIR / 'output' / args.label
    output_dir.mkdir(parents=True, exist_ok=True)
    pick_export = """
        SELECT po.* EXCLUDE (seasons_variance), pc.capital AS fitzgerald_spielberger_capital
        FROM pick_outcomes AS po
        JOIN pick_capital AS pc ON pc.pick_id = po.pick_id AND pc.chart = 'fitzgerald_spielberger'
        ORDER BY po.draft_year, po.pick
    """
    con.sql(pick_export).write_csv(str(output_dir / 'pick_outcomes.csv'))
    score_export = "SELECT * FROM gm_scores ORDER BY credit_type, chart, total_per_draft DESC"
    con.sql(score_export).write_csv(str(output_dir / 'gm_scores.csv'))
    ledger_export = "SELECT * FROM trade_ledger ORDER BY trade_date, trade_id, franchise, direction"
    con.sql(ledger_export).write_csv(str(output_dir / 'trade_ledger.csv'))
    run_config = json.dumps({'label': args.label, **settings}, indent=2) + '\n'
    (output_dir / 'run_config.json').write_text(run_config, encoding='utf-8')
    print_summary(con)
    con.close()
    return output_dir


def print_summary(con: duckdb.DuckDBPyConnection) -> None:
    """Print the top and bottom of the default leaderboard (final say, Fitzgerald-Spielberger, 4+ drafts).

    :param con: Connection holding the gm_scores temp table
    """
    leaderboard = """
        SELECT executive, teams, first_draft || '-' || last_draft AS years, drafts, picks, trades
             , draft_soe, trade_net, total_soe, total_ci90_low || ' to ' || total_ci90_high AS ci90, total_per_draft
        FROM gm_scores
        WHERE credit_type = 'final_say' AND chart = 'fitzgerald_spielberger' AND drafts >= 4
        ORDER BY total_per_draft DESC
    """
    ranked = con.sql(leaderboard).fetchdf()
    print(f"\n{len(ranked)} executives with 4+ drafts (final say). Top 10 by total seasons over expected per draft:")
    print(ranked.head(10).to_string(index=False))
    print("\nBottom 10:")
    print(ranked.tail(10).to_string(index=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    output_dir = run_analysis(parse_args())
    print(f"\nResults: {output_dir}")
