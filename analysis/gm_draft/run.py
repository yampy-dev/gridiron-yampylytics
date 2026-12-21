"""Run the GM draft analysis: set parameters, execute sql/ in order, write output/<label>/.

Usage (from the repo root):
    uv run python analysis/gm_draft/run.py                          # plays → output/plays/
    uv run python analysis/gm_draft/run.py --measure depth          # depth-chart weights → output/depth/
    uv run python analysis/gm_draft/run.py --measure roster         # v1 roster seasons → output/roster/
    uv run python analysis/gm_draft/run.py --measure av             # Approximate Value (draft-only) → output/av/
    uv run python analysis/gm_draft/run.py --measure skill_epa      # EPA above backup (QB/RB/WR/TE) → output/skill_epa/
    uv run python analysis/gm_draft/run.py --measure madden         # Madden rating above replacement → output/madden/
    uv run python analysis/gm_draft/run.py --measure value --position-value market --credit tenure --window split \
        --front-seven split
        # the one season value, playing time x quality (PLAN.md) → output/value_market_tenure_split_edge/
    uv run python analysis/gm_draft/run.py --position-value market  # weighted by salary → output/plays_market/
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
DRAFT_ONLY_MEASURES = ('av', 'av_career', 'skill_epa')  # No per-team value after a trade, so trades are left out
DEFAULT_STATUSES = ['ACT', 'RES', 'INA', 'PUP']  # Active, reserve/IR, game-day inactive, PUP
DEFAULT_PICK_WINDOW = {'skill_epa': 12}  # Only ~40% of picks are skill players, so look wider for comparables
SPLIT_WINDOW = (6, 12)  # --window split: (round 1, rounds 2-7). Round-1 value falls too steeply for a wide window
MARKET_SEASONS = (2017, 2025)  # Contract history is complete from 2017; these seasons set the position weights
QUALITY_CAP = 3.0  # value: no single quality reading above 3x an average starter (small-sample blowups)
CHARGE_REGRESS = 0.0  # Blend charge: pull toward position average; best on the value measure (trade_charge.py)


def parse_args() -> argparse.Namespace:
    """Parse command-line settings for a run.

    :return: Parsed arguments
    """
    parser = argparse.ArgumentParser(description="GM draft analysis: seasons with team vs. draft capital")
    parser.add_argument(
        '--measure',
        choices=['plays', 'depth', 'starter', 'roster', 'av', 'av_career', 'skill_epa', 'madden', 'value', 'season_av'],
        default='plays',
        help="Value per season: snaps vs a typical starter (plays), depth-chart level weights (depth), "
             "starter share (starter), 1 per season on the roster (roster), or PFR Approximate Value with the "
             "drafting team (av) or anywhere (av_career), or EPA above a backup for QB/RB/WR/TE picks "
             "(skill_epa), or Madden rating above replacement at his position (madden), or the one season "
             "value, playing time x quality (value; see sql/02a_value_quality.sql), or PFR's season "
             "AV with each team, as is (season_av; run with --position-value none). av, av_career and "
             "skill_epa are draft-only (no trades).",
    )
    parser.add_argument(
        '--quality', choices=['standard', 'madden'], default='standard',
        help="value: quality from Madden plus a second opinion (AV with the drafting team, else EPA for QBs) "
             "(standard), or Madden alone (madden)",
    )
    parser.add_argument(
        '--no-position-normalize', action='store_true',
        help="depth/plays: compare to the average starter at any position instead of at the player's position",
    )
    parser.add_argument(
        '--position-value', choices=['none', 'market', 'market_sqrt'], default='none',
        help="Weight each season by the position's veteran salary market (market), its square root (market_sqrt), "
             "or not at all (none). Not for AV, which has no per-season rows.",
    )
    parser.add_argument(
        '--expected-by', choices=['slot', 'slot_position'], default=None,
        help="Expected value from nearby picks (slot), or also adjusted for how the pick's position usually does "
             "in that round (slot_position). Default: slot_position with --position-value, else slot.",
    )
    parser.add_argument(
        '--madden-rated-only', action='store_true',
        help="madden: count only real ratings; filled-in seasons get replacement level (a check on the filling)",
    )
    parser.add_argument('--plays-cap', type=float, default=1.5, help="plays: max value for a single game")
    parser.add_argument('--label', default=None, help="Output folder name under output/ (default: the measure)")
    parser.add_argument('--first-draft-year', type=int, default=2000, help="Earliest draft to score")
    parser.add_argument('--last-season', type=int, default=None, help="Latest roster season (default: latest in data)")
    parser.add_argument(
        '--pick-window', type=int, default=None,
        help="Picks within this many slots are comparable (default 6; 12 for skill_epa)",
    )
    parser.add_argument(
        '--window', choices=['fixed', 'split'], default='fixed',
        help=f"Comparable window: --pick-window everywhere (fixed), or ±{SPLIT_WINDOW[0]} slots in round 1 and "
             f"±{SPLIT_WINDOW[1]} after (split; overrides --pick-window)",
    )
    parser.add_argument(
        '--front-seven', choices=['combined', 'split'], default='combined',
        help="Front-seven groups: DL and LB as rosters list them (combined), or edge rusher / interior / off-ball "
             "linebacker by role (split; see sql/00b_front_seven.sql)",
    )
    parser.add_argument(
        '--credit', choices=['career', 'tenure'], default='career',
        help="A drafted player later traded away: his seasons with the new team also count for the pick (career), "
             "or the pick is graded only up to the trade, against comparable picks over the same span (tenure)",
    )
    parser.add_argument(
        '--trade-charge', choices=['actual', 'blend'], default='actual',
        help="What a team gives up when it trades a player away: what he did for the new team (actual, zero-sum), "
             "or half that and half what he projected to keep doing for it (blend; see sql/03b_trade_charge.sql)",
    )
    parser.add_argument(
        '--charge-span', choices=['stay', 'control'], default='stay',
        help="blend: project a traded player over the seasons he then spent with the new team (stay), or over the "
             "seasons the trading team still controlled him, from his contract (control; see sql/03b_trade_charge.sql)",
    )
    parser.add_argument(
        '--traded-picks', choices=['truncate', 'credit'], default='truncate',
        help="tenure: a drafted player traded away is graded only up to the trade (truncate), or over the pick's "
             "whole span with the trade charge credited to the pick (credit; see sql/03b_trade_charge.sql)",
    )
    parser.add_argument(
        '--draft-year-window', type=int, default=0, help="Compare to drafts this many years apart (0 = same class)",
    )
    parser.add_argument(
        '--comparable-cap', type=float, default=0.95,
        help="A comparable pick counts for at most this percentile of its round and class (1 = no cap)",
    )
    parser.add_argument('--min-weeks', type=int, default=2, help="Weeks on the roster needed for a season to count")
    parser.add_argument('--include-practice-squad', action='store_true', help="Count practice squad (DEV) seasons")
    parser.add_argument('--db', default=str(REPO_ROOT / 'gridiron_yampylytics.db'), help="DuckDB database path")
    parser.add_argument(
        '--export-seasons', action='store_true',
        help="Also write player_seasons.csv (every player-season value, by team), traded_players.csv and "
             "season_ledger.csv (every season's value, its ingredients and who gets the credit). Large; for "
             "trade_charge.py and other per-season work, not committed",
    )
    return parser.parse_args()


def load_madden(con: duckdb.DuckDBPyConnection, needed: bool) -> None:
    """Expose Madden player-season ratings as madden_ratings (left empty unless the madden or value measure runs).

    :param con: Analysis connection
    :param needed: Whether the madden or value measure is running
    """
    has_table = con.sql("""
        SELECT count(*) FROM information_schema.tables WHERE table_schema = 'madden' AND table_name = 'player_seasons'
    """).fetchone()[0]
    if needed and not has_table:
        raise RuntimeError("madden.player_seasons not in the database: run download-madden, process-madden, "
                           "then create-duckdb-tables")
    if not has_table:  # Other measures don't use it, so an empty table is enough
        con.execute("""
            CREATE OR REPLACE TEMP TABLE madden_ratings
                (season INTEGER, yamplayer_id VARCHAR, grp VARCHAR, overall DOUBLE, z DOUBLE, fill_type VARCHAR)
        """)
        return
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE madden_ratings AS
        SELECT season::INTEGER AS season, yamplayer_id, "group" AS grp, overall::DOUBLE AS overall, z::DOUBLE AS z
            , fill_type
        FROM madden.player_seasons
        WHERE {needed}
    """)


def run_analysis(args: argparse.Namespace) -> Path:
    """Execute every SQL step and export the result tables.

    :param args: Parsed run settings
    :return: Output directory for this run
    """
    con = duckdb.connect(args.db, read_only=True)
    con.execute("SET threads = 1")  # Fixed summation order, so unchanged inputs give byte-identical outputs
    last_season = args.last_season or con.sql("SELECT max(season) FROM nflverse.rosters_weekly").fetchone()[0]
    statuses = DEFAULT_STATUSES + (['DEV'] if args.include_practice_squad else [])
    if args.position_value != 'none' and args.measure in ('av', 'av_career'):
        raise ValueError("--position-value needs per-season values, which AV doesn't have")
    if args.position_value != 'none' and args.measure == 'season_av':
        raise ValueError("season_av is AV as PFR gives it, with its own position split: run with --position-value none")
    default_expected_by = 'slot' if args.position_value == 'none' else 'slot_position'
    expected_suffix = '' if args.expected_by in (None, default_expected_by) else f'_{args.expected_by}'
    args.expected_by = args.expected_by or default_expected_by
    if args.pick_window is None:
        args.pick_window = DEFAULT_PICK_WINDOW.get(args.measure, 6)
    round1_window, later_window = SPLIT_WINDOW if args.window == 'split' else (args.pick_window, args.pick_window)
    settings = {
        'first_draft_year': args.first_draft_year, 'last_season': last_season, 'window_scheme': args.window,
        'pick_window_round1': round1_window, 'pick_window': later_window, 'credit': args.credit,
        'draft_year_window': args.draft_year_window,
        'min_weeks': args.min_weeks, 'counted_statuses': statuses, 'measure': args.measure,
        'position_normalize': not args.no_position_normalize, 'plays_cap': args.plays_cap,
        'draft_only': args.measure in DRAFT_ONLY_MEASURES, 'position_value': args.position_value,
        'market_first_season': MARKET_SEASONS[0], 'market_last_season': MARKET_SEASONS[1],
        'expected_by': args.expected_by, 'comparable_cap': args.comparable_cap,
        'madden_fill': not args.madden_rated_only, 'front_seven': args.front_seven,
        'quality': args.quality, 'quality_cap': QUALITY_CAP, 'trade_charge': args.trade_charge,
        'charge_regress': CHARGE_REGRESS, 'charge_span': args.charge_span, 'traded_picks': args.traded_picks,
    }
    value_suffix = ('' if args.position_value == 'none' else f'_{args.position_value}') + expected_suffix
    value_suffix += '_rated_only' if args.madden_rated_only else ''
    value_suffix += '_madden_quality' if args.measure == 'value' and args.quality == 'madden' else ''
    value_suffix += ('_tenure' if args.credit == 'tenure' else '') + ('_split' if args.window == 'split' else '')
    value_suffix += '_edge' if args.front_seven == 'split' else ''
    value_suffix += '_blend' if args.trade_charge == 'blend' else ''
    value_suffix += '_control' if args.charge_span == 'control' else ''
    value_suffix += '_credit' if args.traded_picks == 'credit' else ''
    value_suffix += f'_thru{args.last_season}' if args.last_season else ''  # Default: latest season in the data
    args.label = args.label or args.measure + ('_raw' if args.no_position_normalize else '') + value_suffix
    for name, value in settings.items():
        con.execute(f"SET VARIABLE {name} = ?", [value])
    load_madden(con, args.measure in ('madden', 'value'))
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
    ledger_export = "SELECT * FROM trade_ledger ORDER BY trade_date, trade_id, franchise, direction, asset_type, asset, value"
    con.sql(ledger_export).write_csv(str(output_dir / 'trade_ledger.csv'))
    grades_export = """
        SELECT pg.*, po.player, po.franchise, po.final_say
        FROM pick_grades AS pg
        JOIN pick_outcomes AS po ON po.pick_id = pg.pick_id
        ORDER BY pg.pick_id
    """
    con.sql(grades_export).write_csv(str(output_dir / 'pick_grades.csv'))  # Traded-away picks, all told (08)
    if args.measure in ('depth', 'plays'):  # The learned weights, so they can be audited
        weights_export = "SELECT grp, lvl, round(weight, 3) AS weight FROM depth_weights ORDER BY grp, lvl"
        con.sql(weights_export).write_csv(str(output_dir / 'depth_weights.csv'))
    if args.measure == 'value':  # What each pick's graded seasons were made of (small; for the report)
        ingredients_export = """
            SELECT pick_id, count(*) AS seasons, round(sum(pt), 2) AS playing_time
                 , round(sum(pt * quality) / nullif(sum(pt), 0), 2) AS quality, any_value(grp) AS grp
            FROM season_ledger
            WHERE how = 'draft'
            GROUP BY pick_id
            ORDER BY pick_id
        """
        con.sql(ingredients_export).write_csv(str(output_dir / 'pick_ingredients.csv'))
    if args.export_seasons:  # Per-season values and traded players, for per-season work outside the SQL
        seasons_export = """
            SELECT sv.season, sv.franchise, sv.yamplayer_id, coalesce(ppw.grp, career.grp) AS grp, sv.value
            FROM player_season_value AS sv
            LEFT JOIN player_position_weight AS ppw
                ON ppw.season = sv.season AND ppw.franchise = sv.franchise AND ppw.yamplayer_id = sv.yamplayer_id
            LEFT JOIN player_position_weight AS career
                ON career.season IS NULL AND career.yamplayer_id = sv.yamplayer_id
            WHERE sv.yamplayer_id IS NOT NULL
            ORDER BY sv.yamplayer_id, sv.season, sv.franchise
        """
        con.sql(seasons_export).write_csv(str(output_dir / 'player_seasons.csv'))
        traded_export = """
            SELECT trade_id, trade_date, trade_season, in_season, credit_year, gave, received, yamplayer_id, pfr_name
            FROM trade_rows
            WHERE is_player
            ORDER BY trade_date, trade_id, yamplayer_id
        """
        con.sql(traded_export).write_csv(str(output_dir / 'traded_players.csv'))
        ledger_seasons = "SELECT * FROM season_ledger ORDER BY yamplayer_id, season, franchise"
        con.sql(ledger_seasons).write_csv(str(output_dir / 'season_ledger.csv'))
        if args.front_seven == 'split':  # Where each front-seven role came from, for coverage checks
            roles_export = """
                SELECT yamplayer_id, NULL::INTEGER AS season, role, source FROM front_seven_player
                UNION ALL
                SELECT yamplayer_id, season, role, source FROM front_seven_season
                ORDER BY yamplayer_id, season
            """
            con.sql(roles_export).write_csv(str(output_dir / 'front_seven_roles.csv'))
    if args.trade_charge == 'blend':  # Every traded player's actual, projected and charge, so they can be audited
        charges_export = """
            SELECT tc.trade_id, tr.trade_date, tr.pfr_name AS player, tc.* EXCLUDE (trade_id)
            FROM trade_charges AS tc
            JOIN (SELECT trade_id, yamplayer_id, any_value(trade_date) AS trade_date, any_value(pfr_name) AS pfr_name
                  FROM trade_rows WHERE is_player GROUP BY trade_id, yamplayer_id) AS tr
                ON tr.trade_id = tc.trade_id AND tr.yamplayer_id = tc.yamplayer_id
            ORDER BY tr.trade_date, tc.trade_id, tc.yamplayer_id
        """
        con.sql(charges_export).write_csv(str(output_dir / 'trade_charges.csv'))
    if args.position_value != 'none':  # The salary-based position weights, so they can be audited
        market_export = """
            SELECT grp, cap_pct, round(market_weight, 3) AS market_weight
                 , round(market_sqrt_weight, 3) AS market_sqrt_weight
            FROM position_market
            ORDER BY market_weight DESC
        """
        con.sql(market_export).write_csv(str(output_dir / 'position_weights.csv'))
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
