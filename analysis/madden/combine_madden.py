"""Combine downloaded Madden spreadsheets into one table with consistent columns.

Usage (from the repo root, after fetch_madden.py):
    uv run --with openpyxl python analysis/madden/combine_madden.py

Reads data/madden/raw/<edition>/*.xlsx and writes data/madden/madden_ratings.csv: one row per
player per edition, with the NFL season the launch roster is for, franchise code, name parts,
position, overall rating, identity fields where the edition has them (age, jersey, birthdate,
college, height, weight) and every attribute rating under a standard name.
"""

import re
import sys
from pathlib import Path

import pandas as pd
from fetch_madden import EDITIONS, FULL_RATINGS, RAW_DIR

OUTPUT_PATH = RAW_DIR.parent / "madden_ratings.csv"
NICKNAME_TO_FRANCHISE = {
    "cardinals": "ARI",
    "falcons": "ATL",
    "ravens": "BAL",
    "bills": "BUF",
    "panthers": "CAR",
    "bears": "CHI",
    "bengals": "CIN",
    "browns": "CLE",
    "cowboys": "DAL",
    "broncos": "DEN",
    "lions": "DET",
    "packers": "GB",
    "texans": "HOU",
    "colts": "IND",
    "jaguars": "JAX",
    "jagaurs": "JAX",
    "chiefs": "KC",
    "rams": "LA",
    "chargers": "LAC",
    "raiders": "LV",
    "dolphins": "MIA",
    "vikings": "MIN",
    "patriots": "NE",
    "saints": "NO",
    "giants": "NYG",
    "jets": "NYJ",
    "eagles": "PHI",
    "steelers": "PIT",
    "seahawks": "SEA",
    "49ers": "SF",
    "buccaneers": "TB",
    "titans": "TEN",
    "redskins": "WAS",
    "commanders": "WAS",
    "washington": "WAS",
    "football team": "WAS",
}
# Standard name: header keys seen across editions (see standard_header: 'PLYR_FIRSTNAME', 'First_Name'
# and 'FirstName' all become 'firstname'; 'OverallRating' becomes 'overall')
COLUMN_ALIASES = {
    "team": ["team"],
    "full_name": ["fullname", "name", "player", "playername"],
    "first_name": ["firstname", "first"],
    "last_name": ["lastname", "last"],
    "position": ["position", "pos"],
    "overall": ["overall", "ovr"],
    "age": ["age"],
    "jersey": ["jerseynumber", "jerseynum", "jersey", "number"],
    "birthdate": ["birthdate", "dob"],
    "college": ["college", "school"],
    "height": ["height"],
    "weight": ["weight"],
    "years_pro": ["yearspro", "experience", "exp"],
}


def standard_header(header: object) -> str:
    """Reduce a header to a key: lowercase letters and digits only, without a 'plyr' prefix or
    'rating' suffix, so spellings from different editions line up.

    :param header: Raw column header, e.g. 'PLYR_OVERALLRATING', 'Jersey #', 'Throw Accuracy Short'
    :return: Key, e.g. 'overall', 'jersey', 'throwaccuracyshort'
    """
    key = re.sub(r"[^a-z0-9]+", "", str(header).strip().lower())
    key = key.removeprefix("plyr")
    return key.removesuffix("rating") or key


def franchise_from(text: object) -> str | None:
    """Map a Madden team name or file name to our franchise code.

    :param text: e.g. 'Ravens', 'baltimore_ravens_madden_nfl_2003', 'Washington Football Team'
    :return: Franchise code, or None if no team name is found
    """
    lowered = str(text).lower().replace("_", " ")
    for nickname, franchise in NICKNAME_TO_FRANCHISE.items():
        if re.search(rf"\b{re.escape(nickname)}\b", lowered):
            return franchise
    return None


def read_sheet(path: Path) -> pd.DataFrame:
    """Read one spreadsheet, finding the header row if it isn't the first row.

    :param path: Spreadsheet path
    :return: Raw rows with standardized headers
    """
    raw = pd.read_excel(path, header=None)
    header_row = next(
        i for i, row in raw.head(10).iterrows() if row.astype(str).str.lower().str.contains("overall|ovr").any()
    )
    sheet = raw.iloc[header_row + 1 :].reset_index(drop=True)
    sheet.columns = [standard_header(column) for column in raw.iloc[header_row]]
    sheet = sheet.loc[:, ~sheet.columns.duplicated()]
    overall = next(column for column in sheet.columns if column in COLUMN_ALIASES["overall"])
    return sheet[pd.to_numeric(sheet[overall], errors="coerce").notna()]  # Drops blank and repeated header rows


def standardize(sheet: pd.DataFrame, file_team: str | None) -> pd.DataFrame:
    """Rename known columns to standard names and fill in the team from the file name if needed.

    :param sheet: Raw rows with standardized headers
    :param file_team: Franchise code parsed from a team file's name (None for full-league files)
    :return: Rows with standard identity columns plus every attribute column
    """
    renames = {}
    for standard, aliases in COLUMN_ALIASES.items():
        match = next((column for column in sheet.columns if column in aliases and column not in renames), None)
        if match:
            renames[match] = standard
    sheet = sheet.rename(columns=renames)
    if "birthdate" not in sheet and {"birthyear", "birthmonth", "birthday"} <= set(sheet.columns):
        parts = sheet[["birthyear", "birthmonth", "birthday"]].apply(pd.to_numeric, errors="coerce")
        sheet["birthdate"] = pd.to_datetime(parts.set_axis(["year", "month", "day"], axis=1), errors="coerce")
    if "full_name" not in sheet and {"first_name", "last_name"} <= set(sheet.columns):
        sheet["full_name"] = (
            sheet["first_name"].astype(str).str.strip() + " " + sheet["last_name"].astype(str).str.strip()
        )
    sheet["franchise"] = sheet["team"].map(franchise_from) if "team" in sheet else file_team
    if file_team:
        sheet["franchise"] = sheet["franchise"].fillna(file_team)
    return sheet


def combine() -> pd.DataFrame:
    """Read every edition's files into one table.

    :return: One row per player per edition
    """
    editions = []
    for slug, (label, season) in EDITIONS.items():
        edition_dir = RAW_DIR / slug
        if not edition_dir.exists():
            continue
        files = sorted(edition_dir.glob("*.xls*"))
        sheets = []
        for path in files:
            file_team = None if FULL_RATINGS.search(path.name) else franchise_from(path.stem)
            sheets.append(standardize(read_sheet(path), file_team).assign(source_file=path.name))
        edition = pd.concat(sheets, ignore_index=True).assign(edition=label, season=season)
        print(
            f"Madden {label} (season {season}): {len(files)} files, {len(edition)} players, "
            f"{edition['franchise'].isna().sum()} without a team"
        )
        editions.append(edition)
    combined = pd.concat(editions, ignore_index=True)
    combined = combined[combined["full_name"].notna() & combined["overall"].notna()]
    front = [
        "edition",
        "season",
        "franchise",
        "full_name",
        "first_name",
        "last_name",
        "position",
        "overall",
        *[
            column
            for column in COLUMN_ALIASES
            if column not in ("team", "full_name", "first_name", "last_name", "position", "overall")
        ],
        "team",
        "source_file",
    ]
    front = [column for column in front if column in combined.columns]
    return combined[front + sorted(column for column in combined.columns if column not in front)]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    table = combine()
    table.to_csv(OUTPUT_PATH, index=False)
    print(f"\nWrote {OUTPUT_PATH}: {len(table)} rows, {table.shape[1]} columns")
