"""The "other than that, Mrs. Lincoln" view: steady pickers vs. home-run hitters.

Usage (from the repo root, after the measures it reads have been run):
    uv run python analysis/gm_draft/mrs_lincoln.py

For each GM (final say) and each base measure, from that measure's pick outcomes. Each pick's value
over what its slot usually gives is first divided by the spread of all picks in its draft class,
so a pick reads as "how unusual for his class" whatever the era (a 2003 bust has had 20 seasons to
pile up; a 2023 bust, two). Only classes with MIN_SEASONS or more seasons count: younger classes
are mostly noise, and scaling them would blow that noise up. Per pick:
    full            average pick
    without_best    average pick without his single best pick (without_worst: without his single worst)
    without_both    without his best and worst pick
    trimmed         average after dropping his top and bottom 10% of picks: his typical pick
    capped          every pick capped at the league's 5th / 95th percentile pick, then averaged:
                    stars still count as hits, just not as five hits
    hit_rate        share of his picks that beat their slot
    median          his middle pick
    top3_share      share of his total surplus (positive picks) that came from his three best
    top3_value      his three best picks' value combined (the home runs)
    dial            rank at each trim level, 0% to 25%: steady GMs stay put, lottery GMs slide
    top_trimmed     the picks the 25% trim drops from the top, best first (bottom_trimmed: from the bottom,
                    worst first; trim_cut: how many from each end)
    label           typical pick (trimmed) x home runs (top3_value), split at the median GM:
                    both / steady / home-run hitter / neither
90% ranges for trimmed, capped and hit_rate come from resampling each GM's picks (1,000 times,
fixed seed). Short records land at both extremes, so those three are also shrunk toward the
average GM by their own noise (*_shrunk, same rule as the composite), and ranks and labels use the
shrunk versions. Writes output/mrs_lincoln/<base>.csv for each base.
"""
import argparse
import sys
from pathlib import Path
import numpy as np
import pandas as pd

ANALYSIS_DIR = Path(__file__).resolve().parent
BASES = {
    'playing_time': 'plays_market', 'av': 'av', 'madden': 'madden', 'value': 'value_market_tenure_split_edge_blend_control_credit',
    # The page's two metrics (D12-D14)
    'value_thru2025': 'value_market_tenure_split_edge_blend_control_credit_thru2025',
    'season_av_thru2025': 'season_av_slot_position_tenure_split_edge_blend_control_credit_thru2025',
}
TRIM = 0.10
DIAL = [0.0, 0.05, 0.10, 0.15, 0.20, 0.25]
CAP_PERCENTILES = (0.05, 0.95)
RESAMPLES = 1000
SEED = 2026
MIN_SEASONS = 3


def parse_args() -> argparse.Namespace:
    """Parse command-line settings.

    :return: Parsed arguments
    """
    parser = argparse.ArgumentParser(description="Steady pickers vs home-run hitters")
    parser.add_argument('--credit-type', default='final_say', choices=['final_say', 'gm_title'])
    parser.add_argument('--min-drafts', type=int, default=4, help="GMs ranked and labeled (others still scored)")
    parser.add_argument('--bases', nargs='+', choices=list(BASES), default=list(BASES),
                        help="Bases to score (default: all)")
    return parser.parse_args()


def trimmed_mean(values: np.ndarray, share: float) -> float:
    """Mean after dropping the top and bottom share of values (at least nothing, at most all but one).

    :param values: Pick values
    :param share: Share to drop from each end
    :return: Trimmed mean
    """
    ordered = np.sort(values)
    cut = min(int(len(ordered) * share), (len(ordered) - 1) // 2)
    return float(ordered[cut:len(ordered) - cut].mean())


def resampled_range(values: np.ndarray, statistic: str, cap: tuple[float, float], rng: np.random.Generator,
                    hits: np.ndarray | None = None) -> tuple[float, float]:
    """90% range of a statistic from resampling picks with replacement.

    :param values: Pick values
    :param statistic: 'trimmed', 'capped' or 'hit_rate'
    :param cap: League (low, high) caps for the capped statistic
    :param rng: Random generator (fixed seed, so ranges are reproducible)
    :param hits: For hit_rate: 1/0 per eligible pick
    :return: (5th, 95th) percentile
    """
    data = hits if statistic == 'hit_rate' else values
    if data is None or len(data) < 2:
        return (np.nan, np.nan)
    samples = rng.choice(data, size=(RESAMPLES, len(data)), replace=True)
    if statistic == 'trimmed':
        ordered = np.sort(samples, axis=1)
        cut = min(int(len(data) * TRIM), (len(data) - 1) // 2)
        draws = ordered[:, cut:len(data) - cut].mean(axis=1)
    elif statistic == 'capped':
        draws = np.clip(samples, *cap).mean(axis=1)
    else:
        draws = samples.mean(axis=1)
    return tuple(np.percentile(draws, [5, 95]))


def gm_rows(picks: pd.DataFrame, credit_type: str) -> pd.DataFrame:
    """Every column for every GM from one base measure's pick outcomes.

    :param picks: pick_outcomes.csv of the base measure
    :param credit_type: 'final_say' or 'gm_title'
    :return: One row per GM
    """
    rng = np.random.default_rng(SEED)
    picks = picks[picks['seasons_elapsed'] >= MIN_SEASONS]
    class_spread = picks.groupby('draft_year')['seasons_over_expected'].transform('std')
    picks = picks.assign(value=picks['seasons_over_expected'] / class_spread)
    cap = tuple(picks['value'].quantile(list(CAP_PERCENTILES)))
    rows = []
    for gm, group in picks.groupby(credit_type):
        values = group['value'].to_numpy(dtype=float)
        ordered = np.sort(values)
        hits = (values > 0).astype(float)
        positive = ordered[ordered > 0]
        best, worst = group.loc[group['value'].idxmax()], group.loc[group['value'].idxmin()]
        by_value = group.sort_values('value')
        cut = min(int(len(values) * DIAL[-1]), (len(values) - 1) // 2)  # Picks dropped per end at the last step
        names = (by_value['player'] + ' (' + by_value['draft_year'].astype(int).astype(str) + ')').tolist()
        row = {
            'executive': gm, 'teams': '/'.join(sorted(group['franchise'].unique())),
            'first_draft': int(group['draft_year'].min()), 'last_draft': int(group['draft_year'].max()),
            'drafts': group[['franchise', 'draft_year']].drop_duplicates().shape[0], 'picks': len(values),
            'full': values.mean(), 'without_best': ordered[:-1].mean() if len(values) > 1 else np.nan,
            'without_both': ordered[1:-1].mean() if len(values) > 2 else np.nan,
            'trimmed': trimmed_mean(values, TRIM), 'capped': np.clip(values, *cap).mean(),
            'hit_rate': hits.mean() if len(hits) else np.nan, 'median': float(np.median(values)),
            'top3_share': positive[-3:].sum() / positive.sum() if len(positive) else np.nan,
            'top3_value': ordered[-3:].sum(), 'best_pick': f"{best['player']} ({int(best['draft_year'])})",
            'best_pick_value': best['value'], 'worst_pick': f"{worst['player']} ({int(worst['draft_year'])})",
            'worst_pick_value': worst['value'], 'without_worst': ordered[1:].mean() if len(values) > 1 else np.nan,
            'trim_cut': cut, 'top_trimmed': '; '.join(names[::-1][:cut]), 'bottom_trimmed': '; '.join(names[:cut]),
        }
        for level in DIAL:
            row[f'trim_{int(level * 100)}'] = trimmed_mean(values, level)
        for statistic in ('trimmed', 'capped', 'hit_rate'):
            low, high = resampled_range(values, statistic, cap, rng, hits)
            row[f'{statistic}_ci90_low'], row[f'{statistic}_ci90_high'] = low, high
        rows.append(row)
    return pd.DataFrame(rows)


def shrink(scores: pd.Series, low: pd.Series, high: pd.Series) -> pd.DataFrame:
    """Pull each score toward the average by its own noise (empirical Bayes, like the composite).

    :param scores: Raw scores (board GMs)
    :param low: 5th percentile of each score's resampled range
    :param high: 95th percentile
    :return: shrunk score with its 90% range (shrunk_low, shrunk_high)
    """
    se = (high - low) / (2 * 1.645)
    center = scores.mean()
    true_variance = max(scores.var() - (se ** 2).mean(), 0.05 * scores.var())
    reliability = true_variance / (true_variance + se ** 2)
    shrunk = center + (scores - center) * reliability
    shrunk_se = (true_variance * reliability) ** 0.5
    margin = 1.645 * shrunk_se
    return pd.DataFrame({'shrunk': shrunk, 'shrunk_low': shrunk - margin, 'shrunk_high': shrunk + margin})


def alone_rank(full: pd.Series, changed: pd.Series) -> pd.Series:
    """Rank each GM's changed score against every other GM's unchanged (full) score.

    :param full: Each GM's full average
    :param changed: Each GM's average with one pick removed
    :return: Rank (1 = best) if only his record changed
    """
    beaten_by = (full.to_numpy()[None, :] > changed.to_numpy()[:, None]).sum(axis=1)  # Counts himself if full > changed
    return pd.Series(1 + beaten_by - (full > changed).astype(int).to_numpy(), index=full.index)


def rank_and_label(table: pd.DataFrame, min_drafts: int) -> pd.DataFrame:
    """Rank board GMs on each column and the trim dial, and give each a label.

    :param table: Output of gm_rows
    :param min_drafts: Minimum drafts to be ranked
    :return: The table with *_rank, dial ranks, label and a slide (rank change from 0% to 25% trim)
    """
    board = table['drafts'] >= min_drafts
    for column in ('trimmed', 'capped', 'hit_rate'):
        rows = table.loc[board]
        shrunk = shrink(rows[column], rows[f'{column}_ci90_low'], rows[f'{column}_ci90_high'])
        table.loc[board, f'{column}_shrunk'] = shrunk['shrunk']
        table.loc[board, f'{column}_shrunk_ci90_low'] = shrunk['shrunk_low']
        table.loc[board, f'{column}_shrunk_ci90_high'] = shrunk['shrunk_high']
    ranked = ['full', 'without_best', 'without_worst', 'without_both', 'trimmed_shrunk', 'capped_shrunk',
              'hit_rate_shrunk', 'median', 'top3_value']
    for column in ranked:
        table.loc[board, f'{column}_rank'] = table.loc[board, column].rank(ascending=False, method='min')
    for level in DIAL:
        column = f'trim_{int(level * 100)}'
        table.loc[board, f'{column}_rank'] = table.loc[board, column].rank(ascending=False, method='min')
    for column in ('without_best', 'without_worst'):  # Only his pick removed, against everyone else's full record
        table.loc[board, f'{column}_alone_rank'] = alone_rank(table.loc[board, 'full'], table.loc[board, column])
    table['slide'] = table['trim_25_rank'] - table['trim_0_rank']  # Positive: falls when outliers are trimmed
    typical = table['trimmed_shrunk'] >= table.loc[board, 'trimmed_shrunk'].median()
    homers = table['top3_value'] >= table.loc[board, 'top3_value'].median()
    table['label'] = np.select([typical & homers, typical, homers], ['both', 'steady', 'home-run hitter'], 'neither')
    table.loc[~board, 'label'] = None
    rank_columns = [column for column in table.columns if column.endswith('_rank')]
    table[rank_columns] = table[rank_columns].astype('Int64')
    return table.sort_values('trimmed_shrunk', ascending=False)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    settings = parse_args()
    output_dir = ANALYSIS_DIR / 'output' / 'mrs_lincoln'
    output_dir.mkdir(parents=True, exist_ok=True)
    for base in settings.bases:
        folder = BASES[base]
        outcomes = pd.read_csv(ANALYSIS_DIR / 'output' / folder / 'pick_outcomes.csv')
        result = rank_and_label(gm_rows(outcomes, settings.credit_type), settings.min_drafts)
        result.round(4).to_csv(output_dir / f'{base}.csv', index=False)
        board = result[result['drafts'] >= settings.min_drafts]
        print(f"\n== {base} ({folder}): {len(board)} GMs. Labels: {board['label'].value_counts().to_dict()}")
        columns = ['executive', 'teams', 'full_rank', 'without_best_rank', 'trimmed_shrunk_rank', 'capped_shrunk_rank',
                   'hit_rate_shrunk_rank', 'top3_share', 'slide', 'label', 'best_pick']
        print(board[columns].head(10).round(2).to_string(index=False))
        print("Slide most when outliers are trimmed:")
        print(board.nlargest(6, 'slide')[columns].round(2).to_string(index=False))
