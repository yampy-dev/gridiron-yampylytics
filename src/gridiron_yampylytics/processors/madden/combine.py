"""Combine downloaded Madden spreadsheets into one table with consistent columns.

Reads data/madden/raw/<edition page>/*.xls(x) and returns one row per player per edition, with the
NFL season the launch roster is for, franchise code, name parts, position, overall rating, the
identity fields an edition has (age, jersey, birthdate, college, height, weight) and every
attribute rating under a standard name. Headers drift across editions ('PLYR_FIRSTNAME',
'First_Name', 'FirstName'), so each is reduced to a key before matching to a standard name.
"""
import re
from pathlib import Path
import pandas as pd
from gridiron_yampylytics.loaders.madden import EDITIONS, FULL_RATINGS

NICKNAME_TO_FRANCHISE = {
    'cardinals': 'ARI', 'falcons': 'ATL', 'ravens': 'BAL', 'bills': 'BUF', 'panthers': 'CAR', 'bears': 'CHI',
    'bengals': 'CIN', 'browns': 'CLE', 'cowboys': 'DAL', 'broncos': 'DEN', 'lions': 'DET', 'packers': 'GB',
    'texans': 'HOU', 'colts': 'IND', 'jaguars': 'JAX', 'jagaurs': 'JAX', 'chiefs': 'KC', 'rams': 'LA',
    'chargers': 'LAC', 'raiders': 'LV', 'dolphins': 'MIA', 'vikings': 'MIN', 'patriots': 'NE', 'saints': 'NO',
    'giants': 'NYG', 'jets': 'NYJ', 'eagles': 'PHI', 'steelers': 'PIT', 'seahawks': 'SEA', '49ers': 'SF',
    'buccaneers': 'TB', 'titans': 'TEN', 'redskins': 'WAS', 'commanders': 'WAS', 'washington': 'WAS',
    'football team': 'WAS',
}
# Standard name: header keys seen across editions (see standard_header)
COLUMN_ALIASES = {
    'team': ['team'], 'full_name': ['fullname', 'name', 'player', 'playername'],
    'first_name': ['firstname', 'first'], 'last_name': ['lastname', 'last'],
    'position': ['position', 'pos'], 'overall': ['overall', 'ovr'],
    'age': ['age'], 'jersey': ['jerseynumber', 'jerseynum', 'jersey', 'number'],
    'birthdate': ['birthdate', 'dob'], 'college': ['college', 'school'],
    'height': ['height'], 'weight': ['weight'], 'years_pro': ['yearspro', 'experience', 'exp'],
}
FRONT_COLUMNS = ['edition', 'season', 'franchise', 'full_name', 'first_name', 'last_name', 'position', 'overall',
                 'age', 'jersey', 'birthdate', 'college', 'height', 'weight', 'years_pro', 'team', 'source_file']


def standard_header(header: object) -> str:
    """Reduce a header to a key that lines up across editions.

    Lowercase letters and digits only, without a 'plyr' prefix or a 'rating' suffix.

    :param header: Raw column header, e.g. 'PLYR_OVERALLRATING', 'Jersey #', 'Throw Accuracy Short'
    :return: Key, e.g. 'overall', 'jersey', 'throwaccuracyshort'
    """
    key = re.sub(r'[^a-z0-9]+', '', str(header).strip().lower()).removeprefix('plyr')
    return key.removesuffix('rating') or key


def franchise_from(text: object) -> str | None:
    """Map a Madden team name or team-file name to our franchise code.

    :param text: e.g. 'Ravens', 'baltimore_ravens_madden_nfl_2003', 'Washington Football Team'
    :return: Franchise code, or None if no team name is found
    """
    lowered = str(text).lower().replace('_', ' ')
    for nickname, franchise in NICKNAME_TO_FRANCHISE.items():
        if re.search(rf'\b{re.escape(nickname)}\b', lowered):
            return franchise
    return None


def read_sheet(path: Path) -> pd.DataFrame:
    """Read one spreadsheet, finding the header row and dropping blank or repeated header rows.

    Madden 12's team files repeat the header above every position group.

    :param path: Spreadsheet path
    :return: Rows with standardized header keys
    """
    raw = pd.read_excel(path, header=None)
    is_header = raw.head(10).astype(str).apply(lambda row: row.str.lower().str.contains('overall|ovr').any(), axis=1)
    header_row = is_header.idxmax()
    sheet = raw.iloc[header_row + 1:].reset_index(drop=True)
    sheet.columns = [standard_header(column) for column in raw.iloc[header_row]]
    sheet = sheet.loc[:, ~sheet.columns.duplicated()]
    overall = next(column for column in sheet.columns if column in COLUMN_ALIASES['overall'])
    return sheet[pd.to_numeric(sheet[overall], errors='coerce').notna()]


def parse_birthdates(values: pd.Series) -> pd.Series:
    """Parse birthdates that may be dates, date strings or Excel serial numbers (Madden 19 and 24).

    :param values: Raw birthdate column
    :return: Dates (NaT where unparseable)
    """
    serial = pd.to_numeric(values, errors='coerce')
    from_serial = pd.to_datetime(serial.where(serial.between(5000, 60000)), unit='D', origin='1899-12-30')
    return from_serial.fillna(pd.to_datetime(values.where(serial.isna()), errors='coerce'))


def standardize(sheet: pd.DataFrame, file_team: str | None) -> pd.DataFrame:
    """Rename known columns to standard names and fill the team from a team file's name if needed.

    :param sheet: Rows with standardized header keys
    :param file_team: Franchise code parsed from a team file's name (None for full-league files)
    :return: Rows with standard identity columns plus every attribute column
    """
    renames = {}
    for standard, aliases in COLUMN_ALIASES.items():
        match = next((column for column in sheet.columns if column in aliases and column not in renames), None)
        if match:
            renames[match] = standard
    sheet = sheet.rename(columns=renames)
    if 'birthdate' not in sheet and {'birthyear', 'birthmonth', 'birthday'} <= set(sheet.columns):
        parts = sheet[['birthyear', 'birthmonth', 'birthday']].apply(pd.to_numeric, errors='coerce')
        sheet['birthdate'] = pd.to_datetime(parts.set_axis(['year', 'month', 'day'], axis=1), errors='coerce')
    if 'birthdate' in sheet:
        sheet['birthdate'] = parse_birthdates(sheet['birthdate'])
    if 'full_name' not in sheet and {'first_name', 'last_name'} <= set(sheet.columns):
        first, last = sheet['first_name'].astype(str).str.strip(), sheet['last_name'].astype(str).str.strip()
        sheet['full_name'] = first + ' ' + last
    sheet['franchise'] = sheet['team'].map(franchise_from) if 'team' in sheet else file_team
    if file_team:
        sheet['franchise'] = sheet['franchise'].fillna(file_team)
    return sheet


def combine_madden(raw_dir: Path) -> pd.DataFrame:
    """Read every downloaded edition into one table.

    :param raw_dir: data/madden/raw
    :return: One row per player per edition
    """
    editions = []
    for slug, (label, season) in EDITIONS.items():
        files = sorted((raw_dir / slug).glob('*.xls*'))
        if not files:
            continue
        sheets = []
        for path in files:
            file_team = None if FULL_RATINGS.search(path.name) else franchise_from(path.stem)
            sheets.append(standardize(read_sheet(path), file_team).assign(source_file=path.name))
        edition = pd.concat(sheets, ignore_index=True).assign(edition=label, season=season)
        print(f"  Madden {label} (season {season}): {len(files)} files, {len(edition)} players")
        editions.append(edition)
    combined = pd.concat(editions, ignore_index=True)
    combined = combined[combined['full_name'].notna() & combined['overall'].notna()]
    front = [column for column in FRONT_COLUMNS if column in combined.columns]
    return combined[front + sorted(column for column in combined.columns if column not in front)]
