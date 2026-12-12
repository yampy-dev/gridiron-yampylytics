"""Build the GM draft report page from the committed results.

Usage (from the repo root, after run.py and composite.py):
    uv run python analysis/gm_draft/report/build_report.py

Reads output/ (nine composite versions: 3 playing-time x 3 production, the plays/av/skill_epa/madden
pick outcomes, the plays trade
ledgers and the honors from pro_bowls.py), packs them into one JSON blob and writes
report/gm_draft_report.html from template.html.
"""
import json
import sys
from pathlib import Path
import pandas as pd

REPORT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = REPORT_DIR.parent / 'output'
PLAYS_VERSIONS = {'market': 'composite_plays_market', 'original': 'composite', 'sqrt': 'composite_plays_market_sqrt'}
PRODUCTION_SUFFIX = {'av': '', 'half': '_prod_half', 'madden': '_prod_madden'}
VERSIONS = {  # page key 'playing time|production': composite folder
    f'{plays}|{production}': folder + suffix
    for plays, folder in PLAYS_VERSIONS.items() for production, suffix in PRODUCTION_SUFFIX.items()
}
LENSES = ['playing_time', 'production', 'efficiency', 'trades']
CREDIT = 'final_say'


def composite_rows(folder: str) -> dict[str, dict]:
    """Load one composite version as {executive: fields}.

    :param folder: Composite output folder name
    :return: Per-executive scores, ranges and ranks
    """
    table = pd.read_csv(OUTPUT_DIR / folder / 'composite.csv')
    rows = {}
    for record in table.to_dict('records'):
        lens_fields = {lens: [f'{lens}_z', f'{lens}_z_ci90', f'{lens}_rank'] for lens in LENSES}
        row = {'lens': {lens: [record[field] for field in fields] for lens, fields in lens_fields.items()}}
        for scope in ('overall', 'draft'):
            for kind in ('shrunk', 'raw'):
                name = f'{scope}_{kind}'
                fields = [name, f'{name}_ci90_low', f'{name}_ci90_high', f'{name}_rank']
                row[name] = [record[field] for field in fields]
        row['spread'] = record['draft_rank_spread']
        rows[record['executive']] = row
    return rows


def pick_rows() -> list[list]:
    """Every pick since 2000, with its over-expected value under each measure.

    :return: [gm, year, round, pick, team, player, position, plays, market, sqrt, av, skill_epa,
              probowls, allpro, probowls_over, allpro_over, madden]
    """
    columns = ['pick_id', CREDIT, 'draft_year', 'round', 'pick', 'franchise', 'player', 'position']
    picks = pd.read_csv(OUTPUT_DIR / 'plays' / 'pick_outcomes.csv')
    picks = picks[columns].set_index('pick_id')
    for key, folder in (('plays', 'plays'), ('market', 'plays_market'), ('sqrt', 'plays_market_sqrt'),
                        ('av', 'av'), ('skill_epa', 'skill_epa')):
        outcomes = pd.read_csv(OUTPUT_DIR / folder / 'pick_outcomes.csv').set_index('pick_id')
        picks[key] = outcomes['seasons_over_expected'].reindex(picks.index).round(2)
    honors = pd.read_csv(OUTPUT_DIR / 'pro_bowls' / 'pick_honors.csv').set_index('pick_id')
    for column in ('probowls', 'allpro', 'probowls_over', 'allpro_over'):
        picks[column] = honors[column].reindex(picks.index).round(2)
    madden = pd.read_csv(OUTPUT_DIR / 'madden' / 'pick_outcomes.csv').set_index('pick_id')
    picks['madden'] = madden['seasons_over_expected'].reindex(picks.index).round(2)
    picks = picks.sort_values(['draft_year', 'pick']).astype(object).where(picks.notna(), None)
    return picks.reset_index(drop=True).values.tolist()


def trade_rows() -> list[list]:
    """Every trade side, netted under each plays version.

    :return: [gm, date, team, received, gave, net plays, net market, net sqrt]
    """
    sides = None
    for key, folder in (('plays', 'plays'), ('market', 'plays_market'), ('sqrt', 'plays_market_sqrt')):
        ledger = pd.read_csv(OUTPUT_DIR / folder / 'trade_ledger.csv')
        net = ledger.groupby(['trade_id', 'franchise'])['value'].sum().round(2).rename(key)
        if sides is None:
            by_direction = ledger.groupby(['trade_id', 'franchise', 'direction'])['asset']
            assets = by_direction.agg(lambda x: '; '.join(map(str, x)))
            info = ledger.groupby(['trade_id', 'franchise']).agg(gm=(CREDIT, 'first'), date=('trade_date', 'first'))
            info['received'] = assets.xs('in', level='direction').reindex(info.index).fillna('')
            info['gave'] = assets.xs('out', level='direction').reindex(info.index).fillna('')
            sides = info
        sides[key] = net
    sides = sides.reset_index().sort_values('date')
    return sides[['gm', 'date', 'franchise', 'received', 'gave', 'plays', 'market', 'sqrt']].values.tolist()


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


def lincoln_rows() -> dict[str, list[list]]:
    """The steady-vs-home-run view for each base measure (ranked GMs only), from mrs_lincoln.py.

    :return: {base: [row per GM in LINCOLN_FIELDS order]}
    """
    tables = {}
    for base in ('playing_time', 'av', 'madden'):
        table = pd.read_csv(OUTPUT_DIR / 'mrs_lincoln' / f'{base}.csv')
        tables[base] = table[table['trimmed_shrunk_rank'].notna()][LINCOLN_FIELDS].values.tolist()
    return tables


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
    composites = {key: composite_rows(folder) for key, folder in VERSIONS.items()}
    info = pd.read_csv(OUTPUT_DIR / 'composite_plays_market' / 'composite.csv')
    gms = info[['executive', 'teams', 'first_draft', 'last_draft', 'drafts', 'picks', 'trades']].values.tolist()
    data = {'gms': gms, 'versions': composites, 'picks': pick_rows(), 'trades': trade_rows(),
            'honors': honor_rows(info['executive'].tolist()), 'lincoln': lincoln_rows()}
    blob = json.dumps(clean(data), separators=(',', ':'), allow_nan=False)
    template = (REPORT_DIR / 'template.html').read_text(encoding='utf-8')
    page_path = REPORT_DIR / 'gm_draft_report.html'
    page_path.write_text(template.replace('/*__DATA__*/null', blob), encoding='utf-8')
    return page_path


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    path = build()
    print(f"Wrote {path} ({path.stat().st_size / 1024:.0f} KB)")
