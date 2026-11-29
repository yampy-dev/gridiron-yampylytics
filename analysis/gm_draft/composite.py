"""Blend the GM draft measures into one composite, keeping every input and its uncertainty visible.

Usage (from the repo root, after the measures it reads have been run):
    uv run python analysis/gm_draft/composite.py
    uv run python analysis/gm_draft/composite.py --weights playing_time=1,production=1,efficiency=0.5,trades=1
    uv run python analysis/gm_draft/composite.py --plays-version plays_market   # salary-weighted
    uv run python analysis/gm_draft/composite.py --plays-version plays_market --production half

Lenses (each scored per draft run, from that measure's output/<measure>/ files):
    playing_time  plays: draft picks only (seasons of play over expected)
                  --plays-version picks which plays run feeds playing_time and trades (e.g. plays_market)
    production    av: AV with the drafting team over expected (draft-only), or with --production:
                  madden (Madden rating above replacement) or half (each standardized, averaged).
                  Both sources' scores and ranks are always in the output.
    efficiency    skill_epa: EPA above a backup over expected, skill picks only (draft-only)
    trades        plays: trade results (seasons received minus given up)

Each lens is put on one scale (standard deviations from the average GM), with a 90% range. The
draft composite blends the three draft lenses; the overall composite adds trades. Two versions:
    raw     the standardized scores as they are
    shrunk  each GM's lens score pulled toward average by its own noise (same rule for every GM:
            less evidence, more pull), so a few lucky picks don't count like a long track record
Ranges assume each lens's errors move together (the lenses share the same picks), which is the
cautious choice: it gives wider ranges than treating them as independent.
"""
import argparse
import sys
from pathlib import Path
import pandas as pd

ANALYSIS_DIR = Path(__file__).resolve().parent
Z90 = 1.645
LENSES = {  # lens: (measure folder, score column, has its own trade-based range)
    'playing_time': ('plays', 'draft_soe', False),
    'production': ('av', 'draft_soe', False),
    'efficiency': ('skill_epa', 'draft_soe', False),
    'trades': ('plays', 'trade_net', True),
}
DRAFT_LENSES = ['playing_time', 'production', 'efficiency']


def parse_args() -> argparse.Namespace:
    """Parse command-line settings.

    :return: Parsed arguments
    """
    parser = argparse.ArgumentParser(description="Composite GM draft score across measures")
    parser.add_argument('--weights', default='playing_time=1,production=1,efficiency=0.5,trades=1',
                        help="Lens weights as name=value pairs")
    parser.add_argument('--credit-type', default='final_say', choices=['final_say', 'gm_title'])
    parser.add_argument('--min-drafts', type=int, default=4, help="Only GMs with at least this many drafts")
    parser.add_argument('--plays-version', default='plays',
                        help="Output folder of the plays run used for playing_time and trades (e.g. plays_market)")
    parser.add_argument('--production', default='av', choices=['av', 'madden', 'half'],
                        help="Production lens: AV, Madden ratings, or half of each")
    parser.add_argument('--madden-version', default='madden',
                        help="Output folder of the madden run used for production (unweighted, like AV)")
    parser.add_argument('--label', default=None, help="Output folder under output/ (default: composite[_version])")
    return parser.parse_args()


def parse_weights(weights_text: str) -> dict[str, float]:
    """Parse "name=value,..." lens weights.

    :param weights_text: Comma-separated name=value pairs
    :return: Weight per lens
    """
    weights = {}
    for pair in weights_text.split(','):
        name, value = pair.split('=')
        if name.strip() not in LENSES:
            raise ValueError(f"Unknown lens '{name}'. Choose from: {', '.join(LENSES)}")
        weights[name.strip()] = float(value)
    return weights


def trade_standard_errors(credit_type: str, plays_version: str) -> pd.Series:
    """Estimate each GM's trade-score uncertainty from how much his individual trades vary.

    Treats a GM's trades as independent draws: standard error of the total = sqrt(n) x the spread
    of his per-trade results. GMs with a single trade use the league-wide per-trade spread.

    :param credit_type: 'final_say' or 'gm_title'
    :param plays_version: Output folder of the plays run
    :return: Standard error of trade_net per executive
    """
    ledger = pd.read_csv(ANALYSIS_DIR / 'output' / plays_version / 'trade_ledger.csv')
    per_trade = ledger.groupby([credit_type, 'trade_id'])['value'].sum().rename('net').reset_index()
    league_spread = per_trade['net'].std()
    stats = per_trade.groupby(credit_type)['net'].agg(['count', 'std'])
    spread = stats['std'].where(stats['count'] > 1, league_spread).fillna(league_spread)
    return (stats['count'] ** 0.5 * spread).rename('trade_se')


def load_lens(lens: str, credit_type: str, trade_se: pd.Series, plays_version: str,
              measure: str | None = None) -> pd.DataFrame:
    """Load one lens: per-draft score and its standard error for each executive.

    :param lens: Lens name (key of LENSES)
    :param credit_type: 'final_say' or 'gm_title'
    :param trade_se: Trade standard errors from trade_standard_errors
    :param plays_version: Output folder of the plays run, used in place of 'plays'
    :param measure: Output folder to read instead of the lens's usual one (e.g. a madden run)
    :return: DataFrame indexed by executive with score and se (both per draft)
    """
    default_measure, column, is_trades = LENSES[lens]
    measure = measure or (plays_version if default_measure == 'plays' else default_measure)
    scores = pd.read_csv(ANALYSIS_DIR / 'output' / measure / 'gm_scores.csv')
    scores = scores[(scores['credit_type'] == credit_type) & (scores['chart'] == 'fitzgerald_spielberger')]
    scores = scores.set_index('executive')
    if is_trades:
        total_se = trade_se.reindex(scores.index).fillna(0.0)
    else:  # The 90% range around total_soe comes from pick variance only, i.e. the draft part
        total_se = (scores['total_ci90_high'] - scores['total_ci90_low']) / (2 * Z90)
    return pd.DataFrame({'score': scores[column] / scores['drafts'], 'se': total_se / scores['drafts']})


def standardize(lens_data: pd.DataFrame) -> pd.DataFrame:
    """Convert per-draft scores to standard deviations from the average GM, raw and shrunk.

    Shrinkage: the spread of true GM differences is the spread of scores minus the average noise.
    Each GM's z is multiplied by true / (true + his noise), so noisy scores move toward 0.

    :param lens_data: score and se per executive (eligible GMs only)
    :return: z, z_se (raw) and z_shrunk, z_shrunk_se per executive
    """
    spread = lens_data['score'].std()
    z = (lens_data['score'] - lens_data['score'].mean()) / spread
    z_se = lens_data['se'] / spread
    true_variance = max(z.var() - (z_se ** 2).mean(), 0.05)  # Floor keeps shrinkage from zeroing a lens
    reliability = true_variance / (true_variance + z_se ** 2)
    return pd.DataFrame({
        'z': z, 'z_se': z_se,
        'z_shrunk': z * reliability, 'z_shrunk_se': (true_variance * reliability) ** 0.5 * (z_se > 0),
    })


def blend(lens_z: dict[str, pd.DataFrame], weights: dict[str, float], lenses: list[str], kind: str) -> pd.DataFrame:
    """Weighted average of lens z-scores, re-weighting over the lenses each GM has.

    :param lens_z: Standardized lens data per lens
    :param weights: Weight per lens
    :param lenses: Which lenses to blend
    :param kind: 'z' (raw) or 'z_shrunk'
    :return: score, ci90_low, ci90_high per executive
    """
    values = pd.DataFrame({lens: lens_z[lens][kind] for lens in lenses})
    errors = pd.DataFrame({lens: lens_z[lens][f'{kind}_se'] for lens in lenses})
    lens_weights = values.notna() * pd.Series({lens: weights.get(lens, 0.0) for lens in lenses})
    total_weight = lens_weights.sum(axis=1)
    score = (values.fillna(0) * lens_weights).sum(axis=1) / total_weight
    se = (errors.fillna(0) * lens_weights).sum(axis=1) / total_weight  # Errors assumed to move together
    return pd.DataFrame({'score': score, 'ci90_low': score - Z90 * se, 'ci90_high': score + Z90 * se})


def build_composite(args: argparse.Namespace) -> pd.DataFrame:
    """Build the composite table with every lens's inputs, ranks, spread and ranges.

    :param args: Parsed settings
    :return: One row per executive
    """
    weights = parse_weights(args.weights)
    trade_se = trade_standard_errors(args.credit_type, args.plays_version)
    info = pd.read_csv(ANALYSIS_DIR / 'output' / args.plays_version / 'gm_scores.csv')
    info = info[(info['credit_type'] == args.credit_type) & (info['chart'] == 'fitzgerald_spielberger')]
    info_columns = ['teams', 'first_draft', 'last_draft', 'drafts', 'picks', 'trades']
    info = info[info['drafts'] >= args.min_drafts].set_index('executive')[info_columns]
    lens_raw = {lens: load_lens(lens, args.credit_type, trade_se, args.plays_version) for lens in LENSES}
    lens_raw['production_av'] = lens_raw['production']
    lens_raw['production_madden'] = load_lens('production', args.credit_type, trade_se, args.plays_version,
                                              measure=args.madden_version)
    lens_raw = {lens: data.reindex(info.index) for lens, data in lens_raw.items()}
    lens_z = {lens: standardize(data.dropna()).reindex(info.index) for lens, data in lens_raw.items()}
    if args.production == 'madden':
        lens_raw['production'], lens_z['production'] = lens_raw['production_madden'], lens_z['production_madden']
    elif args.production == 'half':  # Average the two standardized lenses, then standardize and shrink that
        halves = pd.DataFrame({
            'score': (lens_z['production_av']['z'] + lens_z['production_madden']['z']) / 2,
            'se': (lens_z['production_av']['z_se'] + lens_z['production_madden']['z_se']) / 2,
        })
        lens_raw['production'], lens_z['production'] = halves, standardize(halves.dropna()).reindex(info.index)
    table = info.copy()
    for lens in [*LENSES, 'production_av', 'production_madden']:
        table[f'{lens}_per_draft'] = lens_raw[lens]['score'].round(3)
        table[f'{lens}_z'] = lens_z[lens]['z'].round(2)
        table[f'{lens}_z_ci90'] = (Z90 * lens_z[lens]['z_se']).round(2)
        table[f'{lens}_rank'] = lens_z[lens]['z'].rank(ascending=False, method='min').astype('Int64')
    draft_ranks = table[[f'{lens}_rank' for lens in DRAFT_LENSES]]  # Trades are a different skill, so kept out
    table['best_draft_lens_rank'] = draft_ranks.min(axis=1)
    table['worst_draft_lens_rank'] = draft_ranks.max(axis=1)
    table['draft_rank_spread'] = table['worst_draft_lens_rank'] - table['best_draft_lens_rank']
    for name, lenses in (('draft', DRAFT_LENSES), ('overall', list(LENSES))):
        for kind, suffix in (('z', 'raw'), ('z_shrunk', 'shrunk')):
            blended = blend(lens_z, weights, lenses, kind)
            column = f'{name}_{suffix}'
            table[column] = blended['score'].round(3)
            table[f'{column}_ci90_low'] = blended['ci90_low'].round(3)
            table[f'{column}_ci90_high'] = blended['ci90_high'].round(3)
            table[f'{column}_rank'] = blended['score'].rank(ascending=False, method='min').astype('Int64')
    return table.sort_values('overall_shrunk', ascending=False).reset_index()


def print_summary(table: pd.DataFrame) -> None:
    """Print top and bottom of the overall (shrunk) composite with each lens's rank.

    :param table: Composite table
    """
    columns = ['executive', 'teams', 'drafts', 'overall_shrunk', 'overall_shrunk_ci90_low', 'overall_shrunk_ci90_high',
               'overall_raw_rank', 'playing_time_rank', 'production_rank', 'efficiency_rank', 'draft_rank_spread',
               'trades_rank']
    print(f"{len(table)} executives. Top 12 by overall composite (shrunk):")
    print(table[columns].head(12).to_string(index=False))
    print("\nBottom 8:")
    print(table[columns].tail(8).to_string(index=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    settings = parse_args()
    composite = build_composite(settings)
    default_label = 'composite' if settings.plays_version == 'plays' else f'composite_{settings.plays_version}'
    default_label += '' if settings.production == 'av' else f'_prod_{settings.production}'
    output_dir = ANALYSIS_DIR / 'output' / (settings.label or default_label)
    output_dir.mkdir(parents=True, exist_ok=True)
    composite.to_csv(output_dir / 'composite.csv', index=False)
    config_text = f"weights={settings.weights}\ncredit_type={settings.credit_type}\nmin_drafts={settings.min_drafts}\n"
    config_text += f"plays_version={settings.plays_version}\nproduction={settings.production}\n"
    config_text += f"madden_version={settings.madden_version}\n"
    (output_dir / 'composite_config.txt').write_text(config_text, encoding='utf-8')
    print_summary(composite)
    print(f"\nResults: {output_dir / 'composite.csv'}")
