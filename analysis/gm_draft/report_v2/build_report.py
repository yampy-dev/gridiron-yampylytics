"""Build the redesigned GM draft report page (one season value, in Yamps) from the committed results.

Usage (from the repo root, after run.py, scoreboard.py, mrs_lincoln.py and pro_bowls.py):
    uv run python analysis/gm_draft/report_v2/build_report.py

Reads output/scoreboard (the leaderboard), the value run (picks, their ingredients, trades and trade
charges), the playing-time comparison run, output/pro_bowls and output/mrs_lincoln/value.csv, packs
them into one JSON blob and writes report_v2/gm_draft_report.html from template.html. The original
page (report/) is left as it was.
"""
import json
import sys
from pathlib import Path
import pandas as pd

REPORT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = REPORT_DIR.parent / 'output'
VALUE_VERSION = 'value_market_tenure_split_edge_blend_control_credit'
CREDIT = 'final_say'
PARTS = ['total', 'drafts', 'trades']


def board_rows(table: pd.DataFrame) -> dict[str, dict]:
    """Leaderboard numbers per GM: each part raw and shrunk, plus the playing-time-only ranks.

    :param table: output/scoreboard/scoreboard.csv
    :return: {gm: {'total': {'raw': [score, low, high, rank], 'shrunk': [...]}, ..., 'pt': {...}}}
    """
    rows = {}
    for record in table.to_dict('records'):
        row = {}
        for part in PARTS:
            row[part] = {kind: [record[f'{part}_{kind}{suffix}'] for suffix in ('', '_ci90_low', '_ci90_high', '_rank')]
                         for kind in ('raw', 'shrunk')}
        row['pt'] = {f'{part}_{kind}': record[f'pt_{part}_{kind}_rank'] for part in ('total', 'drafts') for kind in ('raw', 'shrunk')}
        rows[record['executive']] = row
    return rows


def pick_rows() -> list[list]:
    """Every pick since 2000: value over expected, what it got and was expected, its ingredients and honors.

    over is the pick's line on the GM's ledger (what adds up to his drafts score); grade is the pick
    all told (08_pick_grades.sql), which differs only for a player the drafting team traded away: the
    seasons he gave before the trade plus his share of what the trade brought back.

    :return: [gm, year, round, pick, team, player, position, over, got, expected, seasons, playing time,
              quality, probowls, allpro, probowls_over, allpro_over, grade, traded note, team-only grade]
    """
    outcomes = pd.read_csv(OUTPUT_DIR / VALUE_VERSION / 'pick_outcomes.csv').set_index('pick_id')
    picks = outcomes[[CREDIT, 'draft_year', 'round', 'pick', 'franchise', 'player', 'position']].copy()
    picks['over'] = outcomes['seasons_over_expected'].round(2)
    picks['got'] = outcomes['seasons_with_team'].round(2)
    picks['expected'] = outcomes['seasons_expected'].round(2)
    ingredients = pd.read_csv(OUTPUT_DIR / VALUE_VERSION / 'pick_ingredients.csv').set_index('pick_id')
    for column in ('seasons', 'playing_time', 'quality'):
        picks[column] = ingredients[column].reindex(picks.index)
    honors = pd.read_csv(OUTPUT_DIR / 'pro_bowls' / 'pick_honors.csv').set_index('pick_id')
    for column in ('probowls', 'allpro', 'probowls_over', 'allpro_over'):
        picks[column] = honors[column].reindex(picks.index).round(2)
    grades = pd.read_csv(OUTPUT_DIR / VALUE_VERSION / 'pick_grades.csv').set_index('pick_id')
    picks['grade'] = grades['pick_grade'].reindex(picks.index).fillna(picks['over']).round(2)
    picks['traded'] = traded_notes(outcomes, grades).reindex(picks.index)
    picks['team_only'] = grades['team_only_grade'].reindex(picks.index).fillna(picks['over']).round(2)
    picks = picks.sort_values(['draft_year', 'pick']).astype(object).where(picks.notna(), None)
    return picks.reset_index(drop=True).values.tolist()


def traded_notes(outcomes: pd.DataFrame, grades: pd.DataFrame) -> pd.Series:
    """For each pick whose player the drafting team traded away: what the pick got, in words.

    :param outcomes: pick_outcomes.csv indexed by pick_id
    :param grades: pick_grades.csv indexed by pick_id
    :return: Note text per pick_id
    """
    ledger = pd.read_csv(OUTPUT_DIR / VALUE_VERSION / 'trade_ledger.csv')
    received = ledger[ledger['direction'] == 'in'].groupby(['trade_id', 'franchise'])['asset'].agg('; '.join)
    notes = {}
    for pick_id, grade in grades.iterrows():
        pick = outcomes.loc[pick_id]
        got_back = received.get((grade['trade_id'], pick['franchise']), 'nothing')
        share = '' if grade['share'] > 0.995 else f" ({grade['share']:.0%} of it, shared with the others he was traded with)"
        notes[pick_id] = (f"Traded to {pick['traded_to']} in {int(pick['traded_in_season'])}: {grade['before_trade']:.1f} before the trade, "
                          f"{grade['return_share']:+.1f} back{share}, net of any picks sent with him, for {got_back}. On the GM's own ledger the pick is "
                          f"instead credited what he projected to keep doing ({pick['trade_credit']:.1f}), so {pick['seasons_over_expected']:+.1f}. "
                          f"Counting only his seasons with them: {grade['team_only_grade']:+.1f}.")
    return pd.Series(notes, dtype=object)


def trade_list() -> list[list]:
    """Every trade with each side's assets valued one by one, for the Trades tab and its waterfalls.

    A received pick is valued at its slot (the drafted player, if any, is named but not counted); a received
    player at what he did for the team; a player traded away at his charge. The page words the notes, so
    each asset only carries what it needs: 1 for a future pick, or [actual, projected, seasons of control]
    for a player traded away (seasons null when there were no seasons before the trade to project from).

    :return: [[trade_id, date, [[team, gm, net, [[direction, type, label, value, detail], ...]], ...]], ...]
    """
    ledger = pd.read_csv(OUTPUT_DIR / VALUE_VERSION / 'trade_ledger.csv')
    charges = pd.read_csv(OUTPUT_DIR / VALUE_VERSION / 'trade_charges.csv')
    charges = charges.drop_duplicates(['trade_id', 'player']).set_index(['trade_id', 'player'])
    def detail(row: pd.Series) -> object:
        """What the page needs to explain one asset's value.

        :param row: One trade_ledger row
        :return: 1, a list of charge numbers, or None
        """
        if row['asset_type'] == 'pick':
            return 1 if row['future_pick'] else None
        key = (row['trade_id'], row['asset'])
        if row['direction'] == 'in' or key not in charges.index:
            return None
        charge = charges.loc[key]
        return [round(charge['actual'], 2), round(charge['projected'], 2), None if pd.isna(charge['span']) else int(charge['span'])]
    ledger['detail'] = ledger.apply(detail, axis=1)
    ledger['value'] = ledger['value'].round(2)
    trades = []
    for (trade_id, date), trade in ledger.groupby(['trade_id', 'trade_date'], sort=False):
        sides = []
        for team, side in trade.groupby('franchise', sort=False):
            side = side.sort_values('value', ascending=False)
            assets = side[['direction', 'asset_type', 'asset', 'value', 'detail']].values.tolist()
            sides.append([team, side[CREDIT].iloc[0], round(side['value'].sum(), 2), assets])
        trades.append([int(trade_id), date, sides])
    return sorted(trades, key=lambda trade: trade[1])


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


def lincoln_rows() -> list[list]:
    """The steady-vs-home-run view on the value (ranked GMs only), from mrs_lincoln.py.

    :return: [row per GM in LINCOLN_FIELDS order]
    """
    table = pd.read_csv(OUTPUT_DIR / 'mrs_lincoln' / 'value.csv')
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
    """Write the report page with the data embedded.

    :return: Path of the written page
    """
    table = pd.read_csv(OUTPUT_DIR / 'scoreboard' / 'scoreboard.csv')
    gms = table[['executive', 'teams', 'first_draft', 'last_draft', 'drafts', 'picks', 'trades']].values.tolist()
    weights = pd.read_csv(OUTPUT_DIR / VALUE_VERSION / 'position_weights.csv')
    data = {'gms': gms, 'board': board_rows(table), 'picks': pick_rows(), 'tradeList': trade_list(),
            'honors': honor_rows(table['executive'].tolist()), 'lincoln': lincoln_rows(),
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
