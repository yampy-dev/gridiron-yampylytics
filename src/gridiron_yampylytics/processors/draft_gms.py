"""Attribute every team's draft class to the executive who ran it.

GM tenures are tracked by season, but the draft happens in the spring, so tenure ranges
alone can credit the wrong person (in-season firings, interims, post-draft firings, and
head coaches or owners with final say). This module builds one row per team per draft year:

- ``gm_title``: the person holding the GM job (or de facto GM job) on draft day
- ``final_say``: the person with final authority over the picks (defaults to ``gm_title``)

A base rule fills both from reference/gm_tenures.csv, then reference/draft_gm_overrides.csv
corrects the cases the rule gets wrong. Any draft the rule couldn't settle and no override
covers is flagged ``needs_review``.
"""
from pathlib import Path
from typing import Any
import pandas as pd

MIN_DRAFT_YEAR = 2000

# draft_picks uses PFR-style abbreviations, including pre-relocation codes
DRAFT_TEAM_TO_NFLVERSE = {
    'GNB': 'GB', 'KAN': 'KC', 'NWE': 'NE', 'NOR': 'NO', 'SFO': 'SF', 'TAM': 'TB',
    'LAR': 'LA', 'STL': 'LA', 'LVR': 'LV', 'OAK': 'LV', 'SDG': 'LAC',
}


def title_rank(title: str) -> int:
    """Rank a tenure title by how clearly it marks the person running personnel.

    :param title: Title text from gm_tenures (may hold several comma-separated titles)
    :return: 0 for an outright GM title, 1 for de facto GM, 2 for other titles, 3 for interims
    """
    lowered = str(title).lower()
    if 'interim' in lowered:
        return 3
    if 'de facto' in lowered or 'de-facto' in lowered:
        return 1
    if 'general manager' in lowered or '/gm' in lowered:
        return 0
    return 2


def load_draft_years(draft_picks_file: Path) -> pd.DataFrame:
    """Load the distinct team/draft-year pairs that made picks.

    :param draft_picks_file: Path to nflverse draft_picks.csv
    :return: DataFrame with columns team (nflverse code) and draft_year
    """
    picks = pd.read_csv(draft_picks_file, usecols=['season', 'team'])
    picks = picks[picks['season'] >= MIN_DRAFT_YEAR]
    picks['team'] = picks['team'].replace(DRAFT_TEAM_TO_NFLVERSE)
    draft_years = picks.rename(columns={'season': 'draft_year'})[['team', 'draft_year']].drop_duplicates()
    return draft_years.sort_values(['team', 'draft_year'])


def pick_rule_gm(candidates: pd.DataFrame, draft_year: int) -> tuple[str | None, bool]:
    """Choose the executive for one draft from the tenures that cover its year.

    Incumbents (tenure started before the draft year) beat people who started that year,
    which handles in-season firings and interims. Remaining ties go to the clearest GM
    title, then the earliest start, and are flagged for review.

    :param candidates: gm_tenures rows whose From..To range covers draft_year
    :param draft_year: Draft year being attributed
    :return: Tuple of (chosen person or None, whether the choice needs review)
    """
    if candidates.empty:
        return None, True
    incumbents = candidates[candidates['From'] < draft_year]
    pool = incumbents if not incumbents.empty else candidates
    ranked = pool.assign(rank=pool['Titles'].map(title_rank)).sort_values(['rank', 'From'])
    return ranked.iloc[0]['Person'], len(pool) > 1


def load_overrides(overrides_file: Path) -> pd.DataFrame:
    """Load draft overrides, expanding each year range into one row per draft year.

    :param overrides_file: Path to draft_gm_overrides.csv
    :return: DataFrame keyed by team and draft_year with override columns
    """
    overrides = pd.read_csv(overrides_file, dtype=str).fillna('')
    expanded_rows = []
    for row in overrides.to_dict('records'):
        for draft_year in range(int(row['year_from']), int(row['year_to']) + 1):
            expanded_rows.append({**row, 'draft_year': draft_year})
    expanded = pd.DataFrame(expanded_rows).drop(columns=['year_from', 'year_to'])
    duplicates = expanded[expanded.duplicated(['team', 'draft_year'], keep=False)]
    if not duplicates.empty:
        raise ValueError(f"Overlapping overrides for: {duplicates[['team', 'draft_year']].values.tolist()}")
    return expanded


def build_draft_gm_table(draft_years: pd.DataFrame, tenures: pd.DataFrame, overrides: pd.DataFrame) -> pd.DataFrame:
    """Attribute each team's draft to a GM using the base rule, then apply overrides.

    :param draft_years: Team/draft-year pairs from load_draft_years
    :param tenures: gm_tenures DataFrame (To is NA for ongoing tenures)
    :param overrides: Expanded overrides from load_overrides
    :return: One row per team per draft year with gm_title, final_say, and audit columns
    """
    tenures = tenures.assign(To=tenures['To'].fillna(9999))
    rows = []
    for team, draft_year in draft_years.itertuples(index=False):
        covers_year = (tenures['From'] <= draft_year) & (tenures['To'] >= draft_year)
        candidates = tenures[(tenures['nflverse_code'] == team) & covers_year]
        person, ambiguous = pick_rule_gm(candidates, draft_year)
        tenure_labels = [f"{r.Person} ({r.From}-{'' if r.To == 9999 else int(r.To)})" for r in candidates.itertuples()]
        rows.append({
            'team': team, 'draft_year': draft_year, 'gm_title': person, 'final_say': person, 'source': 'rule',
            'confidence': '', 'needs_review': ambiguous, 'candidates': '; '.join(tenure_labels), 'notes': '',
        })
    result = pd.DataFrame(rows).set_index(['team', 'draft_year'])
    for override in overrides.to_dict('records'):
        key = (override['team'], override['draft_year'])
        if key not in result.index:
            print(f"  ⚠ Override for {key} has no matching draft picks, skipping")
            continue
        if override['gm_title']:
            result.loc[key, 'gm_title'] = override['gm_title']
        result.loc[key, 'final_say'] = override['final_say'] or result.loc[key, 'gm_title']
        audit_columns = ['source', 'confidence', 'needs_review', 'notes']
        result.loc[key, audit_columns] = ['override', override['confidence'], False, override['notes']]
    return result.reset_index()


def build_draft_gms(base_dir: Path | None = None) -> dict[str, Any]:
    """Build reference/draft_gms.csv and print the drafts that still need review.

    :param base_dir: Project root containing data/ (default: current working directory)
    :return: Summary dict with row counts and the output path
    """
    base_dir = base_dir or Path.cwd()
    data_dir = base_dir / 'data'
    print("=" * 80)
    print("BUILDING DRAFT GM ATTRIBUTION")
    print("=" * 80)
    draft_years = load_draft_years(data_dir / 'nflverse' / 'draft_picks.csv')
    tenures = pd.read_csv(data_dir / 'reference' / 'gm_tenures.csv', dtype={'From': 'Int64', 'To': 'Int64'})
    overrides = load_overrides(data_dir / 'reference' / 'draft_gm_overrides.csv')
    draft_gms = build_draft_gm_table(draft_years, tenures, overrides)
    output_file = data_dir / 'reference' / 'draft_gms.csv'
    draft_gms.to_csv(output_file, index=False)
    review = draft_gms[draft_gms['needs_review']]
    split_credit = draft_gms[draft_gms['gm_title'] != draft_gms['final_say']]
    print(f"  ✓ {len(draft_gms)} team drafts ({draft_gms['draft_year'].min()}-{draft_gms['draft_year'].max()})")
    override_count = int((draft_gms['source'] == 'override').sum())
    print(f"  ✓ {override_count} set by override, {len(split_credit)} with split title/final say")
    print(f"  {'⚠' if len(review) else '✓'} {len(review)} drafts need review")
    for row in review.itertuples():
        print(f"    {row.team} {row.draft_year}: rule chose {row.gm_title} from [{row.candidates}]")
    print(f"\nOutput: {output_file}")
    return {'rows': len(draft_gms), 'needs_review': len(review), 'output_file': output_file}
