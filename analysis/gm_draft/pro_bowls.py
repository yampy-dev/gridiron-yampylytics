"""Pro Bowls and All-Pros by drafting GM: who's good at finding stars, wherever they made it.

Usage (from the repo root, after run.py has written output/plays/):
    uv run python analysis/gm_draft/pro_bowls.py

Counts are career totals with any team (PFR via nflverse draft_picks), so a GM gets credit for a
player who made his Pro Bowls elsewhere. Same grading as the main measures: each pick is compared
with picks within --pick-window slots in the same class, so young classes aren't penalized.
All-Pro = first-team AP All-Pro selections.
Writes output/pro_bowls/pick_honors.csv and gm_honors.csv.
"""
import argparse
import sys
from pathlib import Path
import duckdb
import pandas as pd

ANALYSIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = ANALYSIS_DIR.parents[1]
Z90 = 1.645
HONORS = ['probowls', 'allpro']


def parse_args() -> argparse.Namespace:
    """Parse command-line settings.

    :return: Parsed arguments
    """
    parser = argparse.ArgumentParser(description="Pro Bowls and All-Pros over expected by drafting GM")
    parser.add_argument('--pick-window', type=int, default=6, help="Picks within this many slots are comparable")
    parser.add_argument('--credit-type', default='final_say', choices=['final_say', 'gm_title'])
    parser.add_argument('--db', default=str(REPO_ROOT / 'gridiron_yampylytics.db'), help="DuckDB database path")
    return parser.parse_args()


def load_picks(db_path: str, credit_type: str) -> pd.DataFrame:
    """Every scored pick with its credited GM and career honors.

    :param db_path: DuckDB database path
    :param credit_type: 'final_say' or 'gm_title'
    :return: One row per pick
    """
    picks = pd.read_csv(ANALYSIS_DIR / 'output' / 'plays' / 'pick_outcomes.csv')
    picks = picks[['pick_id', 'draft_year', 'round', 'pick', 'franchise', 'player', 'position', credit_type]]
    con = duckdb.connect(db_path, read_only=True)
    honors = con.sql("""
        SELECT season * 1000 + pick AS pick_id, coalesce(probowls, 0) AS probowls, coalesce(allpro, 0) AS allpro
        FROM nflverse.draft_picks
    """).fetchdf()
    con.close()
    return picks.merge(honors, on='pick_id', how='left').fillna({'probowls': 0, 'allpro': 0})


def add_expected(picks: pd.DataFrame, window: int) -> pd.DataFrame:
    """Expected honors from comparable picks: same class, within window slots, excluding the pick itself.

    :param picks: One row per pick with honors
    :param window: Slot window
    :return: picks with <honor>_expected, <honor>_over and <honor>_variance columns
    """
    pairs = picks[['pick_id', 'draft_year', 'pick']].merge(
        picks[['pick_id', 'draft_year', 'pick', *HONORS]], on='draft_year', suffixes=('', '_comp'))
    pairs = pairs[(pairs['pick_id'] != pairs['pick_id_comp']) & ((pairs['pick'] - pairs['pick_comp']).abs() <= window)]
    stats = pairs.groupby('pick_id')[HONORS].agg(['mean', 'var']).fillna(0)
    for honor in HONORS:
        picks[f'{honor}_expected'] = picks['pick_id'].map(stats[(honor, 'mean')])
        picks[f'{honor}_over'] = picks[honor] - picks[f'{honor}_expected']
        picks[f'{honor}_variance'] = picks['pick_id'].map(stats[(honor, 'var')])
    return picks


def gm_table(picks: pd.DataFrame, credit_type: str) -> pd.DataFrame:
    """Sum honors by GM, with per-draft rates and a 90% range on the over-expected total.

    :param picks: Picks with expected columns
    :param credit_type: 'final_say' or 'gm_title'
    :return: One row per GM
    """
    picks = picks.assign(pro_bowler=picks['probowls'] > 0, all_pro_player=picks['allpro'] > 0,
                         draft=picks['franchise'] + picks['draft_year'].astype(str))
    grouped = picks.groupby(credit_type)
    table = pd.DataFrame({
        'teams': grouped['franchise'].agg(lambda x: '/'.join(sorted(set(x)))),
        'first_draft': grouped['draft_year'].min(), 'last_draft': grouped['draft_year'].max(),
        'drafts': grouped['draft'].nunique(), 'picks': grouped.size(),
        'pro_bowlers': grouped['pro_bowler'].sum(), 'all_pro_players': grouped['all_pro_player'].sum(),
    })
    for honor in HONORS:
        table[honor] = grouped[honor].sum()
        table[f'{honor}_expected'] = grouped[f'{honor}_expected'].sum().round(1)
        table[f'{honor}_over'] = grouped[f'{honor}_over'].sum().round(1)
        table[f'{honor}_over_per_draft'] = (table[f'{honor}_over'] / table['drafts']).round(2)
        spread = Z90 * grouped[f'{honor}_variance'].sum() ** 0.5
        table[f'{honor}_ci90_low'] = (table[f'{honor}_over'] - spread).round(1)
        table[f'{honor}_ci90_high'] = (table[f'{honor}_over'] + spread).round(1)
    table.index.name = 'executive'
    return table.sort_values('probowls_over_per_draft', ascending=False).reset_index()


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    settings = parse_args()
    scored = add_expected(load_picks(settings.db, settings.credit_type), settings.pick_window)
    gms = gm_table(scored, settings.credit_type)
    output_dir = ANALYSIS_DIR / 'output' / 'pro_bowls'
    output_dir.mkdir(parents=True, exist_ok=True)
    pick_columns = ['pick_id', 'draft_year', 'round', 'pick', 'franchise', 'player', 'position', settings.credit_type,
                    *[f'{honor}{suffix}' for honor in HONORS for suffix in ('', '_expected', '_over')]]
    scored[pick_columns].round(3).to_csv(output_dir / 'pick_honors.csv', index=False)
    gms.to_csv(output_dir / 'gm_honors.csv', index=False)
    board = gms[gms['drafts'] >= 4]
    columns = ['executive', 'teams', 'drafts', 'probowls', 'probowls_expected', 'probowls_over_per_draft',
               'allpro', 'allpro_over_per_draft', 'pro_bowlers']
    print(f"{len(board)} GMs with 4+ drafts. Top 12 by Pro Bowls over expected per draft:")
    print(board[columns].head(12).to_string(index=False))
    print("\nBottom 8:")
    print(board[columns].tail(8).to_string(index=False))
