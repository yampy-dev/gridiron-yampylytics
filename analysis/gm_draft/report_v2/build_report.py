"""Build the GM draft report page, with a switch between metrics (Madden-based in Yamps, PFR's AV), from the results.

Usage (from the repo root, after run.py for each metric, scoreboard.py --metric madden / av, mrs_lincoln.py
and pro_bowls.py):
    uv run python analysis/gm_draft/report_v2/build_report.py

For each metric in METRICS it reads output/scoreboard/scoreboard_<metric>.csv, the metric's run (picks, their
grades, trades and trade charges) and output/mrs_lincoln/<base>.csv; plus output/pro_bowls. What every metric
shares (GMs, who each pick was, the shape of each trade, honors) is stored once and each metric adds only its
numbers, so a metric costs a fraction of the page; the page puts them back together for the metric chosen.
Writes report_v2/gm_draft_report.html from template.html. The original page (report/) is left as it was.
"""
import json
import sys
from pathlib import Path
import pandas as pd

REPORT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = REPORT_DIR.parent / 'output'
METRICS = {  # The page's metric switch (D12-D14): each in its own units, complete seasons only (D13)
    'madden': {'version': 'value_market_tenure_split_edge_blend_control_credit_thru2025',
               'lincoln': 'value_thru2025'},
    'av': {'version': 'season_av_slot_position_tenure_split_edge_blend_control_credit_thru2025',
           'lincoln': 'season_av_thru2025'},
}
WEIGHTS_VERSION = METRICS['madden']['version']
CREDIT = 'final_say'
PARTS = ['total', 'drafts', 'trades']


def board_rows(table: pd.DataFrame) -> dict[str, dict]:
    """Leaderboard numbers per GM: each part raw and shrunk, plus the playing-time-only ranks where the metric has them.

    :param table: output/scoreboard/scoreboard_<metric>.csv
    :return: {gm: {'total': {'raw': [score, low, high, rank], 'shrunk': [...]}, ..., 'pt': {...} or None}}
    """
    has_pt = 'pt_total_raw_rank' in table
    rows = {}
    for record in table.to_dict('records'):
        row = {}
        for part in PARTS:
            row[part] = {kind: [record[f'{part}_{kind}{suffix}'] for suffix in ('', '_ci90_low', '_ci90_high', '_rank')]
                         for kind in ('raw', 'shrunk')}
        pt_keys = [f'{part}_{kind}' for part in ('total', 'drafts') for kind in ('raw', 'shrunk')]
        row['pt'] = {key: record[f'pt_{key}_rank'] for key in pt_keys} if has_pt else None
        rows[record['executive']] = row
    return rows


def shared_picks(version: str) -> list[list]:
    """What every metric agrees on about each pick: who, when, where, honors, and any trade away.

    :param version: Any metric's run (the picks and trades are the same in all of them)
    :return: [gm, year, round, pick, team, player, position, probowls, allpro, probowls_over, allpro_over,
              traded to, season traded, what the trade brought back] per pick, by year and pick
    """
    outcomes = pd.read_csv(OUTPUT_DIR / version / 'pick_outcomes.csv')
    outcomes = outcomes.sort_values(['draft_year', 'pick']).set_index('pick_id')
    picks = outcomes[[CREDIT, 'draft_year', 'round', 'pick', 'franchise', 'player', 'position']].copy()
    honors = pd.read_csv(OUTPUT_DIR / 'pro_bowls' / 'pick_honors.csv').set_index('pick_id')
    for column in ('probowls', 'allpro', 'probowls_over', 'allpro_over'):
        picks[column] = honors[column].reindex(picks.index).round(2)
    grades = pd.read_csv(OUTPUT_DIR / version / 'pick_grades.csv').set_index('pick_id')
    ledger = pd.read_csv(OUTPUT_DIR / version / 'trade_ledger.csv')
    received = ledger[ledger['direction'] == 'in'].groupby(['trade_id', 'franchise'])['asset'].agg('; '.join)
    traded = grades.index.intersection(picks.index)
    picks['traded_to'] = outcomes.loc[traded, 'traded_to'].reindex(picks.index)
    picks['traded_in'] = outcomes.loc[traded, 'traded_in_season'].reindex(picks.index)
    keys = zip(grades.loc[traded, 'trade_id'], outcomes.loc[traded, 'franchise'])
    got_back = pd.Series([received.get(key, 'nothing') for key in keys], index=traded, dtype=object)
    picks['got_back'] = got_back.reindex(picks.index)
    picks = picks.astype(object).where(picks.notna(), None)
    return picks.values.tolist()


def metric_picks(version: str) -> list[list]:
    """One metric's numbers for each pick, in shared_picks order.

    over is the pick's line on the GM's ledger (what adds up to his drafts score); grade is the pick all
    told (08_pick_grades.sql), which differs only for a player the drafting team traded away: the seasons
    he gave before the trade plus his share of what the trade brought back. The last four explain that.

    :param version: The metric's run
    :return: [over, got, expected, seasons, playing time, quality, grade, team-only grade,
              before the trade, share of the return, share, credited on the GM's ledger] per pick
    """
    outcomes = pd.read_csv(OUTPUT_DIR / version / 'pick_outcomes.csv')
    outcomes = outcomes.sort_values(['draft_year', 'pick']).set_index('pick_id')
    picks = pd.DataFrame(index=outcomes.index)
    picks['over'] = outcomes['seasons_over_expected'].round(2)
    picks['got'] = outcomes['seasons_with_team'].round(2)
    picks['expected'] = outcomes['seasons_expected'].round(2)
    ingredients_path = OUTPUT_DIR / version / 'pick_ingredients.csv'  # Madden-based only: playing time x quality
    ingredients = pd.read_csv(ingredients_path).set_index('pick_id') if ingredients_path.exists() else pd.DataFrame()
    for column in ('seasons', 'playing_time', 'quality'):
        picks[column] = ingredients[column].reindex(picks.index) if column in ingredients else None
    grades = pd.read_csv(OUTPUT_DIR / version / 'pick_grades.csv').set_index('pick_id').reindex(picks.index)
    picks['grade'] = grades['pick_grade'].fillna(picks['over']).round(2)
    picks['team_only'] = grades['team_only_grade'].fillna(picks['over']).round(2)
    picks['before'] = grades['before_trade'].round(2)
    picks['return_share'] = grades['return_share'].round(2)
    picks['share'] = grades['share'].round(3)
    picks['credit'] = outcomes['trade_credit'].where(grades['pick_grade'].notna()).round(2)
    return picks.astype(object).where(picks.notna(), None).values.tolist()


def trade_lists() -> tuple[list[list], dict[str, list[list]]]:
    """Every trade: its shape once (teams, GMs, assets), and each metric's values for it.

    The trade ledgers of all metrics have the same rows in the same order (checked here), so the shape is
    shared and each metric only carries numbers. A received pick is valued at its slot (the drafted player,
    if any, is named but not counted); a received player at what he did for the team; a player traded away
    at his charge, explained by [actual, projected, seasons of control] (seasons null when there were no
    seasons before the trade to project from). The page sorts each side's assets by value.

    :return: shared [[trade_id, date, [[team, gm, [[direction, type, label, future pick 1/0], ...]], ...]], ...]
             by date, and {metric: [[[net, [[value, charge detail or None], ...]], ...per side], ...per trade]} in the same order
    """
    keys = ['trade_id', 'franchise', 'direction', 'asset_type', 'asset']
    ledgers = {metric: pd.read_csv(OUTPUT_DIR / spec['version'] / 'trade_ledger.csv')
               for metric, spec in METRICS.items()}
    first = next(iter(ledgers.values()))
    for metric, ledger in ledgers.items():
        if not ledger[keys].astype(str).equals(first[keys].astype(str)):
            raise ValueError(f"{metric}'s trade ledger doesn't line up with the others")
    order = first.reset_index().sort_values(['trade_date', 'index'], kind='stable')['index']  # Date, then ledger order
    shared, numbers = [], {metric: [] for metric in METRICS}
    details = {}
    for metric, spec in METRICS.items():
        charges = pd.read_csv(OUTPUT_DIR / spec['version'] / 'trade_charges.csv').drop_duplicates(['trade_id', 'player'])
        details[metric] = {}
        for row in charges.to_dict('records'):
            span = None if pd.isna(row['span']) else int(row['span'])
            details[metric][(row['trade_id'], row['player'])] = [round(row['actual'], 2), round(row['projected'], 2), span]
    ordered = first.loc[order]
    for trade_id, trade in ordered.groupby('trade_id', sort=False):
        sides, side_numbers = [], {metric: [] for metric in METRICS}
        for team, side in trade.groupby('franchise', sort=False):
            assets = []
            for row in side.to_dict('records'):
                future = int(bool(row['future_pick'])) if row['asset_type'] == 'pick' else 0
                assets.append([row['direction'], row['asset_type'], row['asset'], future])
            sides.append([team, side[CREDIT].iloc[0], assets])
            for metric, ledger in ledgers.items():
                rows = ledger.loc[side.index]
                values = []
                for row in rows.to_dict('records'):
                    charged = row['asset_type'] == 'player' and row['direction'] == 'out'
                    detail = details[metric].get((row['trade_id'], row['asset'])) if charged else None
                    values.append([round(row['value'], 2), detail])
                side_numbers[metric].append([round(rows['value'].sum(), 2), values])
        shared.append([int(trade_id), trade['trade_date'].iloc[0], sides])
        for metric in METRICS:
            numbers[metric].append(side_numbers[metric])
    return shared, numbers


def current_gms(last_scored: int) -> set[str]:
    """Who had the final say in the draft after the last one scored, so still in the job.

    The last scored draft is the last complete season's (D13), so a GM still in charge would otherwise read as
    "2021-2025", as if he'd left.

    :param last_scored: The last draft year scored
    :return: Names with the final say in that next draft
    """
    attribution = pd.read_csv(REPORT_DIR.parents[2] / 'data' / 'reference' / 'draft_gms.csv')
    return set(attribution.loc[attribution['draft_year'] == last_scored + 1, 'final_say'])


def honor_rows(executives: list[str]) -> dict[str, list]:
    """Pro Bowl and All-Pro totals for each leaderboard GM.

    :param executives: GMs on the leaderboard
    :return: {gm: [pro bowls, expected, over, over per draft, low, high,
                   all-pros, expected, over, over per draft, low, high, pro bowlers, all-pro players]}
    """
    table = pd.read_csv(OUTPUT_DIR / 'pro_bowls' / 'gm_honors.csv').set_index('executive').reindex(executives)
    fields = [f'{honor}{suffix}' for honor in ('probowls', 'allpro')
              for suffix in ('', '_expected', '_over', '_over_per_draft', '_ci90_low', '_ci90_high')]
    return dict(zip(executives, table[[*fields, 'pro_bowlers', 'all_pro_players']].values.tolist()))


LINCOLN_FIELDS = [
    'executive', 'label', 'full_rank', 'without_best_alone_rank', 'without_both_rank', 'trimmed_shrunk',
    'trimmed_shrunk_ci90_low', 'trimmed_shrunk_ci90_high', 'trimmed_shrunk_rank', 'capped_shrunk_rank',
    'hit_rate_shrunk', 'hit_rate_shrunk_ci90_low', 'hit_rate_shrunk_ci90_high', 'hit_rate_shrunk_rank',
    'top3_share', 'top3_value', 'best_pick', 'slide', 'picks', 'drafts',
    'trim_0_rank', 'trim_5_rank', 'trim_10_rank', 'trim_15_rank', 'trim_20_rank', 'trim_25_rank',
    'without_worst_alone_rank', 'worst_pick', 'trim_cut', 'top_trimmed', 'bottom_trimmed',
]


def lincoln_rows(base: str) -> list[list]:
    """The steady-vs-home-run view for one metric (ranked GMs only), from mrs_lincoln.py.

    :param base: The metric's mrs_lincoln base
    :return: [row per GM in LINCOLN_FIELDS order]
    """
    table = pd.read_csv(OUTPUT_DIR / 'mrs_lincoln' / f'{base}.csv')
    return table[table['trimmed_shrunk_rank'].notna()][LINCOLN_FIELDS].values.tolist()


def clean(value: object) -> object:
    """Make a value JSON-safe: numpy numbers to Python numbers, NaN to None.

    :param value: Any value from the tables (nested lists and dicts allowed)
    :return: JSON-serializable value
    """
    if isinstance(value, dict):
        return {key: clean(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [clean(item) for item in value]
    if hasattr(value, 'item'):
        value = value.item()
    if isinstance(value, float) and value != value:
        return None
    return value


def build() -> Path:
    """Write the report page with the data embedded: shared parts once, each metric's numbers separately.

    :return: Path of the written page
    """
    boards = {metric: pd.read_csv(OUTPUT_DIR / 'scoreboard' / f'scoreboard_{metric}.csv') for metric in METRICS}
    table = boards['madden']
    for metric, board in boards.items():
        if set(board['executive']) != set(table['executive']):
            raise ValueError(f"{metric}'s scoreboard has different GMs")
    gms = table[['executive', 'teams', 'first_draft', 'last_draft', 'drafts', 'picks', 'trades']].copy()
    last_scored = int(gms['last_draft'].max())  # Still in charge: ran the last scored draft and the one after it
    gms['current'] = (gms['executive'].isin(current_gms(last_scored)) & gms['last_draft'].eq(last_scored)).astype(int)
    gms = gms.values.tolist()
    weights = pd.read_csv(OUTPUT_DIR / WEIGHTS_VERSION / 'position_weights.csv')
    trades, trade_numbers = trade_lists()
    metrics = {metric: {'board': board_rows(boards[metric]), 'picks': metric_picks(spec['version']),
                        'trades': trade_numbers[metric], 'lincoln': lincoln_rows(spec['lincoln'])}
               for metric, spec in METRICS.items()}
    data = {'gms': gms, 'picks': shared_picks(WEIGHTS_VERSION), 'trades': trades, 'metrics': metrics,
            'honors': honor_rows(table['executive'].tolist()),
            'weights': weights[['grp', 'market_weight']].values.tolist()}
    blob = json.dumps(clean(data), separators=(',', ':'), allow_nan=False)
    template = (REPORT_DIR / 'template.html').read_text(encoding='utf-8')
    page_path = REPORT_DIR / 'gm_draft_report.html'
    page_path.write_text(template.replace('/*__DATA__*/null', blob), encoding='utf-8')
    return page_path


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    path = build()
    print(f"Wrote {path} ({path.stat().st_size / 1024:.0f} KB)")
