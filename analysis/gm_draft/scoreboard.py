"""The GM scoreboard on the one season value: drafts and trades in Yamps, raw and shrunk, with 90% ranges.

Usage (from the repo root, after the runs it reads):
    uv run python analysis/gm_draft/scoreboard.py

Replaces composite.py for the redesign (PLAN.md step 4). The old lenses (playing time, AV, Madden,
EPA) now live inside the one season value, so there's nothing left to blend; what's left is:
    drafts   Yamps over expected per draft: what his picks gave their team minus what picks from
             those slots usually give (from pick variance: 90% range)
    trades   net Yamps per draft from trades (players at their blended charge, picks at slot value;
             90% range from how much his individual trades vary)
    total    drafts + trades
1 Yamp = one season from an average starter at an average-paid position (an average starting QB
season is about 3.1).
Raw is the record as it happened. Shrunk is the best guess at how good he really is: his draft
score is pulled toward the average GM by how noisy it is (same rule for everyone: less evidence,
more pull). Trades count as they are in both views (decided 12/11): their values are already
shrunk at the source (picks at their slot's average, not how they turned out; players traded away
charged half on projection), and each trade is one decision of his with a known price. Shrinking
them again wiped trades out for everyone (spread 1.3 -> 0.08 Yamps per draft): George Paton rose
from 32nd to 9th with the Russell Wilson trade pulled to average. It also gives trades more weight
than drafts, which fits: a trade is more purely the GM's own call than a draft board is.
A comparison version (playing time only, no quality) is scored the same way, for its ranks.
Writes output/scoreboard/scoreboard.csv.
"""
import argparse
import sys
from pathlib import Path
import pandas as pd
from composite import Z90, trade_standard_errors

ANALYSIS_DIR = Path(__file__).resolve().parent
METRICS = {  # metric: (run scored, playing-time-only comparison run or None); complete seasons only (D13)
    'madden': ('value_market_tenure_split_edge_blend_control_credit_thru2025',
               'plays_market_tenure_split_edge_blend_control_credit_thru2025'),
    'av': ('season_av_slot_position_tenure_split_edge_blend_control_credit_thru2025', None),
}
INFO_COLUMNS = ['teams', 'first_draft', 'last_draft', 'drafts', 'picks', 'trades']


def parse_args() -> argparse.Namespace:
    """Parse command-line settings.

    :return: Parsed arguments
    """
    parser = argparse.ArgumentParser(description="GM scoreboard in Yamps, raw and shrunk")
    parser.add_argument('--metric', default='madden', choices=list(METRICS),
                        help="Madden-based value in Yamps, or season AV (D12, D14)")
    parser.add_argument('--credit-type', default='final_say', choices=['final_say', 'gm_title'])
    parser.add_argument('--min-drafts', type=int, default=4, help="Only GMs with at least this many drafts")
    return parser.parse_args()


def shrink(score: pd.Series, se: pd.Series) -> pd.DataFrame:
    """Pull each score toward the average by its own noise, in the score's own units.

    :param score: Per-draft score per GM
    :param se: Its standard error
    :return: shrunk score and the standard error of the shrunk score
    """
    center = score.mean()
    true_variance = max(score.var() - (se ** 2).mean(), 0.05 * score.var())  # Floor keeps a part from vanishing
    reliability = true_variance / (true_variance + se ** 2)
    return pd.DataFrame({'shrunk': center + (score - center) * reliability, 'shrunk_se': (true_variance * reliability) ** 0.5})


def score_version(version: str, credit_type: str, min_drafts: int) -> pd.DataFrame:
    """Drafts, trades and total per draft for one run, raw and shrunk, with ranges and ranks.

    :param version: Run output folder
    :param credit_type: 'final_say' or 'gm_title'
    :param min_drafts: Minimum drafts to be on the board
    :return: One row per GM
    """
    scores = pd.read_csv(ANALYSIS_DIR / 'output' / version / 'gm_scores.csv')
    scores = scores[(scores['credit_type'] == credit_type) & (scores['chart'] == 'fitzgerald_spielberger')]
    scores = scores[scores['drafts'] >= min_drafts].set_index('executive')
    drafts = scores['drafts']
    trade_se = trade_standard_errors(credit_type, version).reindex(scores.index).fillna(0.0)
    parts = {
        'drafts': (scores['draft_soe'] / drafts, (scores['total_ci90_high'] - scores['total_ci90_low']) / (2 * Z90) / drafts),
        'trades': (scores['trade_net'] / drafts, trade_se / drafts),
    }
    table = scores[INFO_COLUMNS].copy()
    shrunk = {}
    for name, (score, se) in parts.items():  # Trades count as they are (see the module docstring)
        shrunk[name] = shrink(score, se) if name == 'drafts' else pd.DataFrame({'shrunk': score, 'shrunk_se': se})
        table[f'{name}_raw'], table[f'{name}_raw_se'] = score, se
        table[f'{name}_shrunk'], table[f'{name}_shrunk_se'] = shrunk[name]['shrunk'], shrunk[name]['shrunk_se']
    table['total_raw'] = parts['drafts'][0] + parts['trades'][0]
    table['total_raw_se'] = (parts['drafts'][1] ** 2 + parts['trades'][1] ** 2) ** 0.5  # Unrelated noise
    table['total_shrunk'] = shrunk['drafts']['shrunk'] + shrunk['trades']['shrunk']
    table['total_shrunk_se'] = (shrunk['drafts']['shrunk_se'] ** 2 + shrunk['trades']['shrunk_se'] ** 2) ** 0.5
    for name in ('drafts', 'trades', 'total'):
        for kind in ('raw', 'shrunk'):
            column = f'{name}_{kind}'
            table[f'{column}_ci90_low'] = table[column] - Z90 * table[f'{column}_se']
            table[f'{column}_ci90_high'] = table[column] + Z90 * table[f'{column}_se']
            table[f'{column}_rank'] = table[column].rank(ascending=False, method='min').astype('Int64')
    return table.drop(columns=[column for column in table.columns if column.endswith('_se')])


def build(metric: str, credit_type: str, min_drafts: int) -> pd.DataFrame:
    """The scoreboard for one metric, plus the playing-time-only ranks for comparison where it has them.

    :param metric: A key of METRICS
    :param credit_type: 'final_say' or 'gm_title'
    :param min_drafts: Minimum drafts to be on the board
    :return: One row per GM, best shrunk total first
    """
    version, playing_time_version = METRICS[metric]
    table = score_version(version, credit_type, min_drafts)
    if playing_time_version:
        playing_time = score_version(playing_time_version, credit_type, min_drafts)
        for name in ('drafts', 'total'):
            for kind in ('raw', 'shrunk'):
                table[f'pt_{name}_{kind}_rank'] = playing_time[f'{name}_{kind}_rank'].reindex(table.index)
    numbers = [column for column in table.columns if column not in INFO_COLUMNS and not column.endswith('_rank')]
    table[numbers] = table[numbers].round(3)
    return table.sort_values('total_shrunk', ascending=False).reset_index()


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    settings = parse_args()
    board = build(settings.metric, settings.credit_type, settings.min_drafts)
    output_dir = ANALYSIS_DIR / 'output' / 'scoreboard'
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f'scoreboard_{settings.metric}.csv'  # scoreboard.csv: the earlier version (through 2026)
    board.to_csv(output_path, index=False)
    columns = ['executive', 'teams', 'drafts', 'total_shrunk', 'total_shrunk_ci90_low', 'total_shrunk_ci90_high',
               'total_raw', 'total_raw_rank', 'drafts_shrunk', 'trades_shrunk']
    columns += ['pt_total_shrunk_rank'] if 'pt_total_shrunk_rank' in board else []
    unit = 'Yamps' if settings.metric == 'madden' else 'AV'
    print(f"{len(board)} GMs. Top 12 by total (shrunk), per draft ({unit}):")
    print(board[columns].head(12).round(2).to_string(index=False))
    print("\nBottom 6:")
    print(board[columns].tail(6).round(2).to_string(index=False))
    clear = ((board['total_shrunk_ci90_low'] > 0) | (board['total_shrunk_ci90_high'] < 0)).mean()
    print(f"\nShrunk total range clear of average: {clear:.0%}. Rank corr raw vs shrunk: "
          f"{board['total_raw_rank'].astype(float).corr(board['total_shrunk_rank'].astype(float)):.3f}")
    print(f"Results: {output_path}")
