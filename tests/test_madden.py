"""Tests for the Madden ratings loader and processors (pure helpers, no downloads or database)."""
import pandas as pd
import pytest
from gridiron_yampylytics.loaders.madden import EDITIONS, choose_files
from gridiron_yampylytics.processors.madden.combine import franchise_from, parse_birthdates, standard_header
from gridiron_yampylytics.processors.madden.match import (
    first_key,
    normalize,
    positions_fit,
    prepare_madden,
    suffix_of,
    unique_candidates,
)
from gridiron_yampylytics.processors.madden.values import fill_player


def test_editions_map_to_the_season_they_launch_for() -> None:
    """Madden 2004 is the 2003 season, Madden NFL 25 (2013) the 2013 season, Madden 27 the 2026 season."""
    assert EDITIONS['madden-nfl-2004'] == ('2004', 2003)
    assert EDITIONS['madden-nfl-14'] == ('25 (2014)', 2013)
    assert EDITIONS['madden-nfl-27'] == ('27', 2026)


def test_choose_files_prefers_the_full_file_and_falls_back_to_team_files() -> None:
    """One full-league file wins; otherwise team files, never free agents or roster updates."""
    full = ['/u/ravens.xlsx', '/u/madden_nfl_21_-_full_player_ratings.xlsx', '/u/roster_update_2_week_1.xlsx']
    assert choose_files(full) == ['/u/madden_nfl_21_-_full_player_ratings.xlsx']
    teams = ['/u/baltimore_ravens_madden_nfl_2003.xlsx', '/u/free_agents_madden_nfl_2003.xlsx']
    assert choose_files(teams) == ['/u/baltimore_ravens_madden_nfl_2003.xlsx']


@pytest.mark.parametrize(('header', 'key'), [
    ('PLYR_OVERALLRATING', 'overall'), ('Overall Rating', 'overall'), ('Jersey #', 'jersey'),
    ('First_Name', 'firstname'), ('Throw Accuracy Short', 'throwaccuracyshort'),
])
def test_standard_header_lines_up_spellings(header: str, key: str) -> None:
    """Header spellings from different editions reduce to the same key."""
    assert standard_header(header) == key


@pytest.mark.parametrize(('text', 'franchise'), [
    ('Ravens', 'BAL'), ('st._louis_rams__madden_nfl_2004_', 'LA'), ('Washington Football Team', 'WAS'),
    ('jacksonville_jagaurs_madden_nfl_09', 'JAX'), ('Free Agents', None),
])
def test_franchise_from_team_names_and_files(text: str, franchise: str | None) -> None:
    """Team nicknames and team-file names map to franchise codes."""
    assert franchise_from(text) == franchise


def test_parse_birthdates_reads_excel_serials() -> None:
    """Madden 19 and 24 store birthdates as Excel serial numbers."""
    parsed = parse_birthdates(pd.Series([32833, '1989-02-03 00:00:00', None], dtype=object))
    assert parsed.iloc[0] == pd.Timestamp('1989-11-21')
    assert parsed.iloc[1] == pd.Timestamp('1989-02-03')
    assert pd.isna(parsed.iloc[2])


def test_name_helpers() -> None:
    """Names normalize the same way as the ID hydrators; nicknames and suffixes are recognized."""
    names = pd.Series(["D.J. O'Neal Jr.", 'Darrel  Smith-Jones'])
    assert normalize(names).tolist() == ['dj oneal', 'darrel smith jones']
    assert first_key('mike') == first_key('michael') == 'michael'
    assert suffix_of(pd.Series(['Anthony Johnson Jr', 'Tom Brady', 'Will Fuller V'])).tolist() == ['jr', '', 'v']


def test_positions_fit_allows_real_conversions_only() -> None:
    """Safety/linebacker conversions fit; a quarterback is never a linebacker."""
    assert positions_fit('DB', 'LB')
    assert positions_fit('LS', 'OL')
    assert not positions_fit('QB', 'LB')
    assert positions_fit(None, 'QB')


def test_prepare_madden_handles_initials_quotes_and_aliases() -> None:
    """'W.Walls' gets an initial key, 'Adam "Pacman" Jones' loses the nickname, aliases are applied."""
    names = ['W.Walls', 'Adam "Pacman" Jones', 'Vonte Leach']
    madden = pd.DataFrame({'full_name': names, 'position': ['TE', 'CB', 'FB']})
    aliases = pd.DataFrame({'madden_name': ['Vonte Leach'], 'our_name': ['Vonta Leach']})
    prepared = prepare_madden(madden, aliases)
    assert prepared['name_key'].tolist() == ['w walls', 'adam jones', 'vonta leach']
    assert prepared['group'].tolist() == ['TE', 'DB', 'RB']


def test_unique_candidates_uses_a_suffix_to_break_a_tie() -> None:
    """Two Anthony Johnsons on one team: Madden's 'Jr' picks the Jr.; without a suffix it stays ambiguous."""
    candidates = pd.DataFrame({
        'row': [0, 0, 1, 1], 'yamplayer_id': ['A', 'B', 'A', 'B'],
        'suffix': ['jr', 'jr', '', ''], 'suffix_ours': ['jr', '', 'jr', ''],
    })
    result = unique_candidates(candidates)
    assert result[['row', 'yamplayer_id']].values.tolist() == [[0, 'A']]


def test_fill_player_interpolates_holes_and_carries_edges() -> None:
    """A hole is interpolated; an edge is the nearest rating plus the typical change into that year."""
    player = pd.DataFrame({
        'season': [2010, 2011, 2012, 2013], 'experience': [0, 1, 2, 3],
        'z': [None, 1.0, None, 2.0], 'fill_type': [None, 'rated', None, 'rated'],
    })
    change = pd.Series({1: 0.3, 2: 0.2, 3: 0.1})
    filled = fill_player(player, change).set_index('season')
    assert filled.loc[2012, 'fill_type'] == 'hole'
    assert filled.loc[2012, 'z'] == pytest.approx(1.5)
    assert filled.loc[2010, 'fill_type'] == 'edge'
    assert filled.loc[2010, 'z'] == pytest.approx(0.7)  # Year-2 rating minus the typical year-1 -> year-2 gain


def test_fill_player_marks_players_never_rated() -> None:
    """A player with no rating anywhere is flagged for the replacement-level fill."""
    player = pd.DataFrame({'season': [2010], 'experience': [0], 'z': [None], 'fill_type': [None]})
    assert fill_player(player, pd.Series(dtype=float))['fill_type'].tolist() == ['never_rated']
