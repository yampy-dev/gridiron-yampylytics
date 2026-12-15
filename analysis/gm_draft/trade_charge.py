"""Prototype: what does a team give up when it trades a player away? (PLAN.md, the trade charge)

Usage (from the repo root, after a run with --export-seasons):
    uv run python analysis/gm_draft/trade_charge.py --version plays_market_tenure_split

The receiving team gets what the player actually did for it. What the trading team gave up is a
guess about a future that never happened, so three charges are computed side by side:
    actual      what he went on to do for his new team (today's ledger)
    projected   what he'd likely have kept doing for you: his last three seasons with you (most
                recent weighted heaviest), pulled toward his position's average, then aged forward
                with the typical change for his position and age
    blend       half of each: when a player's value changes after a trade we can't tell whether he
                changed (Watson) or his situation did (Garoppolo, Wilson in Denver)
Each projection runs over a span: the seasons he then spent with the new team (span_actual), or the
years of control the trading team had left (span_control, 12/14): what it actually gave up, since
keeping him past his contract would have been a re-signing decision (free agency, out of scope).
Years of control come from, in order:
    contract   his contract at the trade (nflverse.contracts: complete from 2017, partial 2011-16)
    rookie     years left on his rookie deal (5 years for first-rounders, counting the 5th-year option
               since 2011, which the contract data doesn't list; 4 for everyone else)
    lookup     typical years of control left at his position and age, learned from 2017+ contracts
(The earlier span_tenure, how long players like him usually stayed, is parked: it needed age, and
control is the better question.) Writes trade_charges_prototype.csv, so the pipeline's
trade_charges.csv in the same folder is never overwritten.

How hard to pull toward the average is chosen by how well the projection predicts what players who
were NOT traded did the next season with the same team (printed as a check).
"""
import argparse
import sys
from pathlib import Path
import duckdb
import numpy as np
import pandas as pd

ANALYSIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = ANALYSIS_DIR.parents[1]
WEIGHTS = (5, 4, 3)  # Most recent season first
REGRESS_CHOICES = (0.0, 2.0, 4.0, 6.0, 9.0)  # Phantom weight of position-average seasons
CONTRACT_SEASONS = (2017, 2025)  # Contracts are complete here: these seasons train the control lookup
AGE_BUCKETS = (23, 25, 27, 29, 31, 33)  # Lookup age groups: up to 23, 24-25, ..., 32-33, 34+
TEST_CASES = ['Josh Rosen', 'Deshaun Watson', 'Matthew Stafford', 'Jared Goff', 'Jimmy Garoppolo', 'Khalil Mack', 'DeAndre Hopkins',
              'Russell Wilson', 'Carson Palmer', 'Brett Favre', 'Alex Smith', 'Matt Cassel', 'Matt Schaub', 'Jay Cutler',
              'Kevin Kolb', 'Sam Bradford', 'Jacoby Brissett', 'Richard Seymour']


def parse_args() -> argparse.Namespace:
    """Parse command-line settings.

    :return: Parsed arguments
    """
    parser = argparse.ArgumentParser(description="Prototype trade charge: actual, projected, blend")
    parser.add_argument('--version', default='plays_market_tenure_split', help="Run folder exported with --export-seasons")
    parser.add_argument('--db', default=str(REPO_ROOT / 'gridiron_yampylytics.db'), help="DuckDB database path")
    return parser.parse_args()


def load_seasons(folder: Path, db: str) -> pd.DataFrame:
    """Player-season values (2000+), one row per player, season and team, with his age that season.

    :param folder: Run output folder holding player_seasons.csv
    :param db: DuckDB path (for birth dates)
    :return: season, franchise, yamplayer_id, grp, value, age
    """
    seasons = pd.read_csv(folder / 'player_seasons.csv')
    seasons = seasons[seasons['season'] >= 2000].groupby(['season', 'franchise', 'yamplayer_id'], as_index=False).agg(
        grp=('grp', 'first'), value=('value', 'max'))
    seasons['grp'] = seasons['grp'].fillna('OTHER')  # ~0.2% have no listed position
    with duckdb.connect(db, read_only=True) as con:
        births = con.sql("SELECT yamplayer_id, birth_date FROM nflverse.players WHERE birth_date IS NOT NULL").df()
    births = births.drop_duplicates('yamplayer_id').set_index('yamplayer_id')['birth_date']
    born = pd.to_datetime(seasons['yamplayer_id'].map(births), errors='coerce')
    seasons['age'] = (pd.to_datetime(seasons['season'].astype(str) + '-09-01') - born).dt.days // 365
    return seasons


def aging_curve(seasons: pd.DataFrame) -> pd.Series:
    """Typical change in a player's value from one season to the next, by position and age.

    Among players who are in the league both seasons (any team), smoothed over neighboring ages.

    :param seasons: Output of load_seasons
    :return: Mean change, indexed by (grp, age)
    """
    yearly = seasons.groupby(['yamplayer_id', 'season'], as_index=False).agg(value=('value', 'sum'), grp=('grp', 'first'),
                                                                             age=('age', 'first'))
    following = yearly.assign(season=yearly['season'] - 1)[['yamplayer_id', 'season', 'value']]
    pairs = yearly.merge(following, on=['yamplayer_id', 'season'], suffixes=('', '_next')).dropna(subset=['age'])
    pairs['change'] = pairs['value_next'] - pairs['value']
    means = pairs.groupby(['grp', 'age'])['change'].agg(['sum', 'count'])
    smoothed = {}
    for (grp, age) in means.index:
        near = means.loc[[(grp, a) for a in (age - 1, age, age + 1) if (grp, a) in means.index]]
        smoothed[(grp, age)] = near['sum'].sum() / near['count'].sum() if near['count'].sum() >= 30 else 0.0
    return pd.Series(smoothed).rename_axis(['grp', 'age'])


def position_level(seasons: pd.DataFrame) -> pd.Series:
    """Average season value at each position: what a projection is pulled toward.

    :param seasons: Output of load_seasons
    :return: Mean value per grp
    """
    return seasons.groupby('grp')['value'].mean()


def project(history: list[float], grp: str, age: float | None, span: int, curve: pd.Series, level: pd.Series,
            regress: float) -> float:
    """Projected total value over the next `span` seasons from his recent seasons.

    :param history: His recent season values, most recent first (up to three used)
    :param grp: Position group
    :param age: His age in the last season of history (None if unknown: no aging)
    :param span: Seasons to project
    :param curve: Output of aging_curve
    :param level: Output of position_level
    :param regress: Phantom weight of position-average seasons
    :return: Sum of projected season values (each floored at 0)
    """
    used = history[:len(WEIGHTS)]
    weights = WEIGHTS[:len(used)]
    base = (sum(w * v for w, v in zip(weights, used)) + regress * level.get(grp, 0.0)) / (sum(weights) + regress)
    total, current = 0.0, base
    for step in range(span):
        if age is not None and not np.isnan(age):
            current += curve.get((grp, int(age) + step), 0.0)
        total += max(current, 0.0)
    return total


def choose_regress(seasons: pd.DataFrame, curve: pd.Series, level: pd.Series) -> float:
    """Pick the pull toward average that best predicts next season for players who stayed put.

    :param seasons: Output of load_seasons
    :param curve: Output of aging_curve
    :param level: Output of position_level
    :return: The best regress weight (prints the comparison)
    """
    stays = seasons.sort_values('season')
    rows = []
    for (_, _), stint in stays.groupby(['yamplayer_id', 'franchise']):
        values, years, ages, grp = stint['value'].tolist(), stint['season'].tolist(), stint['age'].tolist(), stint['grp'].iloc[0]
        for i in range(1, len(values)):
            if years[i] - years[i - 1] == 1 and years[i] % 3 == 0:  # Every third season keeps this quick
                rows.append((values[i - 1::-1], grp, ages[i - 1], values[i]))
    actual = np.array([row[3] for row in rows])
    print(f"Projection check: {len(rows):,} player-seasons that stayed with the same team")
    naive = np.array([row[0][0] for row in rows])
    print(f"  last season only:  corr {np.corrcoef(naive, actual)[0, 1]:.3f}, mean miss {np.abs(naive - actual).mean():.3f}")
    best, best_miss = 0.0, np.inf
    for regress in REGRESS_CHOICES:
        guess = np.array([project(row[0], row[1], row[2], 1, curve, level, regress) for row in rows])
        miss = np.abs(guess - actual).mean()
        print(f"  regress {regress:3.0f}:        corr {np.corrcoef(guess, actual)[0, 1]:.3f}, mean miss {miss:.3f}")
        best, best_miss = (regress, miss) if miss < best_miss else (best, best_miss)
    return best


def load_control_sources(db: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Contracts and draft facts per player, for years of control.

    :param db: DuckDB path
    :return: contracts (yamplayer_id, year_signed, years) and drafts (yamplayer_id, draft_year, round)
    """
    with duckdb.connect(db, read_only=True) as con:
        contracts = con.sql("""
            SELECT DISTINCT p.yamplayer_id, c.year_signed::INTEGER AS year_signed
                , CASE  -- First-round rookie deals run 5 years: the 5th-year option (2011+) isn't listed
                    WHEN c.year_signed = c.draft_year AND c.draft_round = 1 AND c.years = 4 THEN 5
                    ELSE c.years::INTEGER
                  END AS years
            FROM nflverse.contracts AS c
            JOIN nflverse.players AS p
                ON p.gsis_id = c.gsis_id
            WHERE c.year_signed > 0 AND c.years > 0 AND p.yamplayer_id IS NOT NULL
        """).df()
        drafts = con.sql("""
            SELECT yamplayer_id, min(season) AS draft_year, min(round) AS round
            FROM nflverse.draft_picks
            WHERE yamplayer_id IS NOT NULL
            GROUP BY yamplayer_id
        """).df()
    return contract_timeline(contracts), drafts


def contract_timeline(contracts: pd.DataFrame) -> pd.DataFrame:
    """The seasons each contract covers: an extension starts when the deal before it ends.

    OTC lists an extension under the year it was signed with only its new years (Russell Wilson's
    2019 extension: 4 years, 2020-23), so each contract starts at the later of its signing year and
    the season after the previous contract ends.

    :param contracts: yamplayer_id, year_signed, years
    :return: The same with start and end (seasons covered, inclusive)
    """
    rows = []
    for player_id, group in contracts.sort_values(['yamplayer_id', 'year_signed', 'years']).groupby('yamplayer_id'):
        previous_end = None
        for deal in group.itertuples():
            start = deal.year_signed if previous_end is None else max(deal.year_signed, previous_end + 1)
            previous_end = start + deal.years - 1
            rows.append((player_id, deal.year_signed, deal.years, start, previous_end))
    return pd.DataFrame(rows, columns=['yamplayer_id', 'year_signed', 'years', 'start', 'end'])


def contract_years_left(contracts: pd.DataFrame, player_id: str, season: int) -> int | None:
    """Seasons left on the contract covering a season, that season included, counting only deals signed
    before it (so not a deal his new team signed him to after a trade).

    :param contracts: From load_control_sources
    :param player_id: yamplayer_id
    :param season: The season in question
    :return: Seasons left, or None if no known contract covers it
    """
    covering = contracts[(contracts['yamplayer_id'] == player_id) & (contracts['year_signed'] < season)
                         & (contracts['start'] <= season) & (contracts['end'] >= season)]  # Signed before that season
    if covering.empty:
        return None
    return int(covering['end'].max() - season + 1)


def rookie_years_left(drafts: pd.Series | None, season: int) -> int | None:
    """Seasons left on his rookie deal in a season, that season included (None if past it or undrafted).

    :param drafts: His row of drafts from load_control_sources (or None)
    :param season: The season in question
    :return: Seasons left, or None
    """
    if drafts is None:
        return None
    length = 5 if drafts['round'] == 1 else 4  # First-rounders: 5 (before 2011 by deal; since, with the option)
    left = int(drafts['draft_year'] + length - season)
    return left if left > 0 else None


def age_bucket(age: float | None) -> int:
    """Lookup age group: the first bucket at or above his age (34+ is its own group).

    :param age: Age (None: treated as a typical 27)
    :return: Bucket key
    """
    age = 27 if age is None or np.isnan(age) else age
    return next((bucket for bucket in AGE_BUCKETS if age <= bucket), AGE_BUCKETS[-1] + 1)


def control_lookup(seasons: pd.DataFrame, contracts: pd.DataFrame) -> pd.Series:
    """Typical contract seasons left by position and age, from seasons where contracts are complete.

    :param seasons: Output of load_seasons
    :param contracts: From load_control_sources
    :return: Mean seasons left, indexed by (grp, age bucket)
    """
    sample = seasons[seasons['season'].between(*CONTRACT_SEASONS)].drop_duplicates(['yamplayer_id', 'season'])
    joined = sample.merge(contracts, on='yamplayer_id')
    joined = joined[(joined['year_signed'] < joined['season']) & (joined['start'] <= joined['season']) & (joined['end'] >= joined['season'])]
    joined = joined.sort_values('end').drop_duplicates(['yamplayer_id', 'season'], keep='last')
    joined['left'] = joined['end'] - joined['season'] + 1
    joined['bucket'] = joined['age'].map(age_bucket)
    return joined.groupby(['grp', 'bucket'])['left'].mean()


def years_of_control(player_id: str, grp: str, age: float | None, season: int, contracts: pd.DataFrame,
                     drafts: dict[str, pd.Series], lookup: pd.Series) -> tuple[int, str]:
    """Seasons the trading team still controlled him: contract, else rookie deal, else the typical left.

    :param player_id: yamplayer_id
    :param grp: Position group
    :param age: Age in his last season before the trade
    :param season: Trade season
    :param contracts: From load_control_sources
    :param drafts: Draft row per player
    :param lookup: Output of control_lookup
    :return: (seasons, source)
    """
    left = contract_years_left(contracts, player_id, season)
    if left is not None:
        return left, 'contract'
    left = rookie_years_left(drafts.get(player_id), season)
    if left is not None:
        return left, 'rookie'
    return max(int(round(lookup.get((grp, age_bucket(None if age is None else age + 1)), 2.0))), 1), 'lookup'


def check_lookup(trades: pd.DataFrame, seasons: pd.DataFrame, contracts: pd.DataFrame, lookup: pd.Series) -> None:
    """How well the lookup alone predicts real contract seasons left, on trades where the contract is known.

    :param trades: traded_players.csv
    :param seasons: Output of load_seasons
    :param contracts: From load_control_sources
    :param lookup: Output of control_lookup
    """
    rows = []
    grps = seasons.groupby('yamplayer_id')['grp'].agg(lambda x: x.mode().iloc[0])
    ages = seasons.groupby(['yamplayer_id', 'season'])['age'].first()
    for trade in trades.dropna(subset=['yamplayer_id']).itertuples():
        known = contract_years_left(contracts, trade.yamplayer_id, trade.trade_season)
        if known is None or trade.yamplayer_id not in grps.index:
            continue
        age = ages.get((trade.yamplayer_id, trade.trade_season - 1))
        guess = lookup.get((grps[trade.yamplayer_id], age_bucket(None if age is None else age + 1)), 2.0)
        rows.append((known, guess))
    known, guess = np.array(rows).T
    print(f"Control lookup check: {len(rows)} trades with a known contract. Mean seasons left: actual {known.mean():.2f}, "
          f"lookup {guess.mean():.2f}; corr {np.corrcoef(known, guess)[0, 1]:.2f}, mean miss {np.abs(known - guess).mean():.2f}")


def charges(trades: pd.DataFrame, seasons: pd.DataFrame, curve: pd.Series, level: pd.Series, regress: float,
            control: tuple[pd.DataFrame, dict[str, pd.Series], pd.Series], last_season: int) -> pd.DataFrame:
    """Every traded player: what he did for the new team, and what the trading team gave up.

    :param trades: traded_players.csv
    :param seasons: Output of load_seasons
    :param curve: Output of aging_curve
    :param level: Output of position_level
    :param regress: Pull toward the position average
    :param control: (contracts, draft row per player, control lookup)
    :param last_season: Latest season in the data
    :return: One row per traded player per trade
    """
    contracts, drafts, lookup = control
    by_player = {pid: group.sort_values('season') for pid, group in seasons.groupby('yamplayer_id')}
    rows = []
    for trade in trades.dropna(subset=['yamplayer_id']).itertuples():
        player = by_player.get(trade.yamplayer_id)
        if player is None:
            continue
        later = trades[(trades['yamplayer_id'] == trade.yamplayer_id) & (trades['gave'] == trade.received)
                       & (trades['trade_date'] > trade.trade_date)]
        end = int((later['trade_season'] - 1 + later['in_season']).min()) if len(later) else last_season
        with_new = player[(player['franchise'] == trade.received) & player['season'].between(trade.trade_season, end)]
        before = player[(player['franchise'] == trade.gave) & (player['season'] < trade.trade_season)]
        before = before if len(before) else player[player['season'] < trade.trade_season]
        history = before.sort_values('season', ascending=False)['value'].tolist()
        grp = player['grp'].mode().iloc[0]
        age = before['age'].iloc[-1] if len(before) else None
        span_actual = max(len(with_new), 1)
        control_left, source = years_of_control(trade.yamplayer_id, grp, age, trade.trade_season, contracts, drafts, lookup)
        span_control = max(min(control_left, last_season - trade.trade_season + 1), 1)
        actual = with_new['value'].sum()
        projected = project(history, grp, age, span_actual, curve, level, regress) if history else 0.0
        projected_control = project(history, grp, age, span_control, curve, level, regress) if history else 0.0
        rows.append({
            'trade_id': trade.trade_id, 'trade_date': trade.trade_date, 'player': trade.pfr_name, 'gave': trade.gave,
            'received': trade.received, 'grp': grp, 'age': age, 'recent': round(history[0], 2) if history else None,
            'span_actual': span_actual, 'span_control': span_control, 'control_source': source,
            'actual': actual, 'projected': projected, 'projected_control': projected_control,
            'blend': (actual + projected) / 2, 'blend_control': (actual + projected_control) / 2,
        })
    return pd.DataFrame(rows)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    settings = parse_args()
    folder = ANALYSIS_DIR / 'output' / settings.version
    seasons = load_seasons(folder, settings.db)
    last_season = int(seasons['season'].max())
    curve, level = aging_curve(seasons), position_level(seasons)
    print("Aging curve, QB and WR (change per season by age):")
    for grp in ('QB', 'WR'):
        print(f"  {grp}: " + ', '.join(f"{age}: {curve.get((grp, age), 0):+.2f}" for age in range(23, 38, 2)))
    regress = choose_regress(seasons, curve, level)
    print(f"Chosen pull toward average: {regress:.0f}")
    contracts, draft_table = load_control_sources(settings.db)
    drafts = {row['yamplayer_id']: row for _, row in draft_table.iterrows()}
    lookup = control_lookup(seasons, contracts)
    trades = pd.read_csv(folder / 'traded_players.csv')
    check_lookup(trades, seasons, contracts, lookup)
    table = charges(trades, seasons, curve, level, regress, (contracts, drafts, lookup), last_season)
    table.round(2).to_csv(folder / 'trade_charges_prototype.csv', index=False)
    print("Years of control from:", table['control_source'].value_counts().to_dict())
    print(table.groupby(table['trade_date'].str[:4].astype(int).ge(2017))['control_source'].value_counts().unstack().rename(index={False: 'before 2017', True: '2017+'}).to_string())
    cases = table[table['player'].isin(TEST_CASES)].sort_values('trade_date')
    columns = ['trade_date', 'player', 'gave', 'received', 'age', 'recent', 'span_actual', 'span_control', 'control_source',
               'actual', 'projected', 'blend', 'projected_control', 'blend_control']
    print(cases[columns].round(1).to_string(index=False))
    print(f"\nAll {len(table):,} traded players: actual {table['actual'].sum():.0f}, projected over actual stay "
          f"{table['projected'].sum():.0f}, projected over control {table['projected_control'].sum():.0f}")
