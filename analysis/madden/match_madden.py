"""Link Madden ratings rows to yamplayer_id, most certain tiers first.

Usage (from the repo root, after combine_madden.py):
    uv run python analysis/madden/match_madden.py

A row only matches when exactly one player fits. Name changes and nicknames no rule can catch are
mapped first from name_aliases.csv (hand-kept, like the draft GM overrides).
Tiers, each tried only for rows still unmatched:
    1 same season + team, same name (full name, first + last, or football name + last)
    2 same season + team, same last name and an equivalent first name (Mike = Michael)
    3 same season, any team, same name (moved after Madden's roster was set)
    4 adjacent seasons (±1), any team, same name, compatible position
    5 all-time player table, same name, career covering the season, compatible position
    6 same season + team, near-identical spelling (Madden typos: 'Vonte Leach', 'Chis Long')
    7 same season, any team, near-identical spelling, compatible position
    8 first initial + last name ('J.Swift', Madden 2004's free agents), seasons ±1, compatible
      position, only when exactly one player fits
    9 same season + team + position group, same last name, any first name (nicknames and name
      changes: Beanie = Chris Wells, Pacman = Adam Jones, Ochocinco = Chad Johnson)
   10 same season, any team, last name + equivalent first name (Will James = William James);
      runs right after tier 3
A player matched by an earlier tier is off the table for the rest of that edition, so namesakes
don't block each other (two Steve Smiths, two Zach Millers).
Tier 1 skips the position and age checks (Madden's labels are sometimes stale); tier 2 allows a
5-year age gap; the broader tiers allow 2.5.
Birthdate (within ~1.5 years; Madden's are sometimes off by days or a year) or age (within 2.5;
some editions' ages are stale) is checked against ours, and a mismatch rejects the match.
If two rows of one edition land on the same player, both are sent to review instead of guessed.
Writes data/madden/madden_matched.csv and analysis/madden/output/ (summary, unmatched, review).
"""

import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

import duckdb
import pandas as pd

ANALYSIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = ANALYSIS_DIR.parents[1]
MADDEN_DIR = REPO_ROOT / "data" / "madden"
OUTPUT_DIR = ANALYSIS_DIR / "output"
ROSTER_TEAM_TO_FRANCHISE = {
    "ARZ": "ARI",
    "BLT": "BAL",
    "CLV": "CLE",
    "HST": "HOU",
    "SL": "LA",
    "STL": "LA",
    "LAR": "LA",
    "SD": "LAC",
    "SDG": "LAC",
    "OAK": "LV",
    "LVR": "LV",
}
NICKNAMES = [  # Each set is one first name for matching purposes
    {"michael", "mike"},
    {"christopher", "chris"},
    {"matthew", "matt"},
    {"robert", "rob", "bob", "bobby", "robbie"},
    {"william", "will", "bill", "billy", "willie"},
    {"james", "jim", "jimmy", "jamie"},
    {"thomas", "tom", "tommy"},
    {"daniel", "dan", "danny"},
    {"joseph", "joe", "joey"},
    {"joshua", "josh"},
    {"anthony", "tony"},
    {"stephen", "steven", "steve"},
    {"benjamin", "ben"},
    {"samuel", "sam", "sammy"},
    {"zachary", "zach", "zack", "zac"},
    {"alexander", "alex"},
    {"andrew", "andy", "drew"},
    {"gregory", "greg"},
    {"jonathan", "jon", "john", "johnny"},
    {"kenneth", "ken", "kenny"},
    {"richard", "rick", "rich", "ricky", "dick"},
    {"ronald", "ron", "ronnie"},
    {"timothy", "tim"},
    {"patrick", "pat"},
    {"peter", "pete"},
    {"edward", "ed", "eddie"},
    {"frederick", "fred", "freddie"},
    {"nicolas", "nick", "nicholas"},
    {"jeffrey", "jeff"},
    {"lawrence", "larry"},
    {"david", "dave"},
    {"gerald", "jerry"},
    {"charles", "charlie", "chuck"},
    {"donald", "don", "donnie"},
    {"douglas", "doug"},
    {"gerard", "jerry"},
    {"jacob", "jake"},
    {"kristopher", "kris"},
    {"leonard", "leon", "lenny"},
    {"nathaniel", "nathan", "nate"},
    {"phillip", "philip", "phil"},
    {"raymond", "ray"},
    {"russell", "russ"},
    {"theodore", "ted", "teddy"},
    {"vincent", "vince"},
    {"walter", "walt"},
    {"cameron", "cam"},
    {"maurice", "mo"},
    {"mitchell", "mitch"},
    {"deonte", "deontay"},
    {"demetrius", "meech"},
]
POSITION_GROUP = {
    "QB": "QB",
    "HB": "RB",
    "RB": "RB",
    "FB": "RB",
    "WR": "WR",
    "TE": "TE",
    "LT": "OL",
    "LG": "OL",
    "C": "OL",
    "RG": "OL",
    "RT": "OL",
    "T": "OL",
    "G": "OL",
    "OT": "OL",
    "OG": "OL",
    "OL": "OL",
    "LE": "DL",
    "RE": "DL",
    "DE": "DL",
    "DT": "DL",
    "NT": "DL",
    "DL": "DL",
    "EDGE": "DL",
    "LOLB": "LB",
    "ROLB": "LB",
    "MLB": "LB",
    "OLB": "LB",
    "ILB": "LB",
    "LB": "LB",
    "SAM": "LB",
    "WILL": "LB",
    "MIKE": "LB",
    "CB": "DB",
    "FS": "DB",
    "SS": "DB",
    "S": "DB",
    "DB": "DB",
    "K": "K",
    "PK": "K",
    "P": "P",
    "LS": "LS",
}
COMPATIBLE = {
    ("DL", "LB"),
    ("LB", "DL"),
    ("TE", "RB"),
    ("RB", "TE"),
    ("LS", "OL"),
    ("OL", "LS"),
    ("LS", "TE"),
    ("TE", "LS"),
    ("LS", "RB"),  # Madden often lists long snappers at FB
    ("RB", "LS"),
    ("DB", "LB"),  # Safety <-> linebacker conversions
    ("LB", "DB"),
    ("TE", "OL"),  # Tight end -> tackle conversions
    ("OL", "TE"),
}


def normalize(names: pd.Series) -> pd.Series:
    """Lowercase, drop punctuation and suffixes, collapse spaces (same rules as the ID hydrators).

    :param names: Raw names
    :return: Normalized names
    """
    normalized = names.fillna("").astype(str).str.lower().str.replace(r"[.'\u2019`]", "", regex=True)
    normalized = normalized.str.replace("-", " ").str.replace(r"\s+", " ", regex=True).str.strip()
    return normalized.str.replace(r" (jr|sr|ii|iii|iv|v)$", "", regex=True)


def suffix_of(names: pd.Series) -> pd.Series:
    """Generational suffix of each name ('jr', 'iii', ...), or '' if none.

    :param names: Raw names
    :return: Lowercase suffix without punctuation
    """
    cleaned = names.fillna("").astype(str).str.lower().str.replace(".", "", regex=False).str.strip()
    return cleaned.str.extract(r" (jr|sr|ii|iii|iv|v)$", expand=False).fillna("")


def first_key(first: str) -> str:
    """Canonical first name: the longest name in its nickname set, or itself.

    :param first: Normalized first name
    :return: Canonical first name
    """
    for names in NICKNAMES:
        if first in names:
            return max(sorted(names), key=len)
    return first


def group_of(position: object) -> str | None:
    """Position group for compatibility checks.

    :param position: Raw position
    :return: Group code or None
    """
    return POSITION_GROUP.get(re.sub(r"[^A-Z]", "", str(position).upper()))


def positions_fit(madden_group: object, roster_group: object) -> bool:
    """True when two position groups could be the same player (unknown counts as a fit).

    :param madden_group: Madden position group
    :param roster_group: Our position group
    :return: Whether they're compatible
    """
    if not madden_group or not roster_group or pd.isna(madden_group) or pd.isna(roster_group):
        return True
    return madden_group == roster_group or (madden_group, roster_group) in COMPATIBLE


def load_people(con: duckdb.DuckDBPyConnection) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Season rosters (one row per player-season-team) and the all-time player table, with name keys.

    :param con: Database connection
    :return: (rosters, players)
    """
    rosters = con.sql("""
        SELECT DISTINCT season, team, yamplayer_id, full_name, first_name, last_name, football_name, position
             , birth_date
        FROM nflverse.rosters
        WHERE yamplayer_id IS NOT NULL AND season >= 2000
        UNION  -- Weekly rosters add practice-squad and short-stay players the season roster leaves out
        SELECT DISTINCT season, team, yamplayer_id, full_name, first_name, last_name, football_name, position
             , birth_date
        FROM nflverse.rosters_weekly
        WHERE yamplayer_id IS NOT NULL AND season >= 2000
    """).fetchdf()
    rosters["franchise"] = rosters["team"].map(lambda code: ROSTER_TEAM_TO_FRANCHISE.get(code, code))
    players = con.sql("""
        SELECT yamplayer_id, display_name AS full_name, first_name, last_name, football_name, position, birth_date,
               rookie_season, last_season
        FROM nflverse.players
        WHERE yamplayer_id IS NOT NULL
    """).fetchdf()
    for table in (rosters, players):
        table["group"] = table["position"].map(group_of)
        table["last_key"] = normalize(table["last_name"])
        table["first_canon"] = normalize(table["first_name"]).str.split(" ").str[0].map(first_key)
        table["birth_date"] = pd.to_datetime(table["birth_date"], errors="coerce")
        table["suffix"] = suffix_of(table["full_name"])
    return rosters, players


def name_keys(table: pd.DataFrame) -> pd.DataFrame:
    """Every exact-name spelling a person goes by: full name, first + last, football name + last.

    :param table: People with full_name, first_name, last_name, football_name
    :return: (index of person, name_key) pairs
    """
    variants = [
        normalize(table["full_name"]),
        normalize(table["first_name"].fillna("") + " " + table["last_name"].fillna("")),
        normalize(table["football_name"].fillna("") + " " + table["last_name"].fillna("")),
    ]
    keys = pd.concat([pd.DataFrame({"person": table.index, "name_key": variant}) for variant in variants])
    return keys[keys["name_key"].str.contains(" ")].drop_duplicates()


def age_ok(madden: pd.DataFrame, birth_dates: pd.Series, tolerance: float = 2.5) -> pd.Series:
    """Check Madden's birthdate (within ~1.5 years) or age (around September 1 of the season) against ours.

    :param madden: Candidate rows with season, age and birthdate
    :param birth_dates: Our birthdate for each candidate
    :param tolerance: Allowed gap in years between Madden's age and ours
    :return: True when consistent or not checkable
    """
    no_birth = pd.Series(pd.NaT, index=madden.index)
    madden_birth = pd.to_datetime(madden["birthdate"], errors="coerce") if "birthdate" in madden else no_birth
    close_birth = madden_birth.isna() | birth_dates.isna() | ((madden_birth - birth_dates).dt.days.abs() <= 550)
    age_at_season = (pd.to_datetime(madden["season"].astype(str) + "-09-01") - birth_dates).dt.days / 365.25
    madden_age = pd.to_numeric(madden["age"], errors="coerce") if "age" in madden else no_birth.astype(float)
    close_age = madden_age.isna() | birth_dates.isna() | ((age_at_season - madden_age).abs() <= tolerance)
    return close_birth & close_age


def unique_candidates(candidates: pd.DataFrame) -> pd.DataFrame:
    """Keep Madden rows with exactly one distinct candidate player.

    When a row has several candidates and Madden's name carries a suffix (Anthony Johnson Jr), the
    candidates with the same suffix are preferred, so a father/son or veteran/rookie pair can split.

    :param candidates: (row, yamplayer_id, ...) pairs
    :return: One row per uniquely matched Madden row
    """
    if {"suffix", "suffix_ours"} <= set(candidates.columns):
        same_suffix = (candidates["suffix"] != "") & (candidates["suffix"] == candidates["suffix_ours"])
        has_same = same_suffix.groupby(candidates["row"]).transform("any")
        candidates = candidates[~has_same | same_suffix]
    counts = candidates.groupby("row")["yamplayer_id"].nunique()
    return candidates[candidates["row"].isin(counts[counts == 1].index)].drop_duplicates("row")


def drop_claimed(candidates: pd.DataFrame, claimed: set[tuple[int, str]]) -> pd.DataFrame:
    """Remove candidates already matched to another row of the same edition by an earlier tier.

    Namesakes otherwise block each other: once the Panthers' Steve Smith is matched exactly, the
    other Steve Smith is the only one left for Madden's Giants row.

    :param candidates: Candidate pairs with season and yamplayer_id
    :param claimed: (season, yamplayer_id) pairs already matched
    :return: Candidates still available
    """
    keys = zip(candidates["season"], candidates["yamplayer_id"])
    return candidates[[key not in claimed for key in keys]]


def run_tier(
    madden: pd.DataFrame,
    people: pd.DataFrame,
    on: list[str],
    tier: int,
    claimed: set[tuple[int, str]],
    season_offset: int = 0,
) -> pd.DataFrame:
    """Join unmatched Madden rows to people on the given keys and keep unique, consistent matches.

    :param madden: Unmatched Madden rows (with row, name_key, last_key, first_canon, group, season, franchise)
    :param people: People rows with the same keys
    :param on: Join keys
    :param tier: Tier number to record
    :param claimed: (season, yamplayer_id) pairs already matched in earlier tiers
    :param season_offset: Allowed season difference for adjacent-season matching
    :return: Matches as (row, yamplayer_id, tier)
    """
    candidates = drop_claimed(madden.merge(people, on=on, suffixes=("", "_ours")), claimed)
    if season_offset:
        candidates = candidates[(candidates["season"] - candidates["season_ours"]).abs() <= season_offset]
    if "rookie_season" in candidates:
        rookie = candidates["rookie_season"].fillna(candidates["season"])
        last = candidates["last_season"].fillna(candidates["season"])
        candidates = candidates[(rookie - 1 <= candidates["season"]) & (candidates["season"] <= last + 1)]
    if tier == 1:  # Exact name on the same team that season: Madden's position and age labels can't overrule it
        return unique_candidates(candidates)[["row", "yamplayer_id"]].assign(tier=tier)
    if "group" not in on:
        candidates = candidates[[positions_fit(a, b) for a, b in zip(candidates["group"], candidates["group_ours"])]]
    tolerance = {2: 5.0, 3: 3.5}.get(tier, 2.5)  # Some editions' ages are years stale; same team or name is strong
    candidates = candidates[age_ok(candidates, candidates["birth_date"], tolerance).to_numpy()]
    return unique_candidates(candidates)[["row", "yamplayer_id"]].assign(tier=tier)


def fuzzy_tier(
    madden: pd.DataFrame,
    roster_names: pd.DataFrame,
    on: list[str],
    tier: int,
    cutoff: float,
    claimed: set[tuple[int, str]],
) -> pd.DataFrame:
    """Near-identical spellings: the best candidate must clear the cutoff and be the only one that does.

    :param madden: Unmatched Madden rows
    :param roster_names: Roster name keys with season, franchise, group, birth_date, yamplayer_id
    :param on: Blocking keys (e.g. season + franchise)
    :param tier: Tier number to record
    :param cutoff: Minimum similarity (0-1) of the normalized names
    :param claimed: (season, yamplayer_id) pairs already matched in earlier tiers
    :return: Matches as (row, yamplayer_id, tier)
    """
    candidates = drop_claimed(madden.merge(roster_names, on=on, suffixes=("", "_ours")), claimed)
    candidates["similarity"] = [
        SequenceMatcher(None, a, b).ratio() for a, b in zip(candidates["name_key"], candidates["name_key_ours"])
    ]
    candidates = candidates[candidates["similarity"] >= cutoff]
    candidates = candidates[[positions_fit(a, b) for a, b in zip(candidates["group"], candidates["group_ours"])]]
    candidates = candidates[age_ok(candidates, candidates["birth_date"]).to_numpy()]
    candidates = candidates.sort_values("similarity", ascending=False).drop_duplicates(["row", "yamplayer_id"])
    return unique_candidates(candidates)[["row", "yamplayer_id"]].assign(tier=tier)


def match(madden: pd.DataFrame, rosters: pd.DataFrame, players: pd.DataFrame) -> pd.DataFrame:
    """Run every tier and resolve players claimed twice within one edition.

    :param madden: Combined Madden rows
    :param rosters: Season rosters
    :param players: All-time players
    :return: madden with yamplayer_id, tier and status columns
    """
    madden = madden.reset_index(drop=True).assign(row=lambda frame: frame.index)
    aliases = pd.read_csv(ANALYSIS_DIR / "name_aliases.csv")  # Name changes and nicknames no rule catches
    madden["full_name"] = (
        madden["full_name"].astype(str).str.replace(r'\s*["“][^"”]*["”]\s*', " ", regex=True).str.strip()
    )  # 'Adam "Pacman" Jones'
    madden["full_name"] = madden["full_name"].replace(dict(zip(aliases["madden_name"], aliases["our_name"])))
    if "last_name" in madden:  # Keep the last-name key consistent with an aliased full name
        aliased = madden["full_name"].isin(aliases["our_name"])
        madden.loc[aliased, "last_name"] = madden.loc[aliased, "full_name"].str.split(" ").str[-1]
    spaced = madden["full_name"].astype(str).str.replace(r"^([A-Z])\.(?=[A-Z][a-z])", r"\1. ", regex=True)  # 'W.Walls'
    madden["name_key"] = normalize(spaced)
    parts = madden["name_key"].str.split(" ")
    madden["last_key"] = normalize(madden["last_name"]) if "last_name" in madden else parts.str[1:].str.join(" ")
    madden["last_key"] = madden["last_key"].where(madden["last_key"] != "", parts.str[1:].str.join(" "))
    madden["first_canon"] = parts.str[0].map(first_key)
    madden["group"] = madden["position"].map(group_of)
    madden["suffix"] = suffix_of(madden["full_name"])
    roster_names = name_keys(rosters).merge(rosters, left_on="person", right_index=True)
    player_names = name_keys(players).merge(players, left_on="person", right_index=True)
    roster_season = roster_names.rename(columns={"season": "season_ours"})
    columns = ["row", "season", "franchise", "name_key", "last_key", "first_canon", "group", "suffix", "age"]
    columns += ["birthdate"] if "birthdate" in madden else []
    keep = [column for column in columns if column in madden]
    matches = []
    claimed: set[tuple[int, str]] = set()
    season_of = madden.set_index("row")["season"]

    def record(found: pd.DataFrame) -> None:
        """Keep a tier's matches and mark those players as taken in their edition."""
        matches.append(found)
        claimed.update(zip(season_of.loc[found["row"]], found["yamplayer_id"]))

    tiers = [
        (roster_names, ["season", "franchise", "name_key"], 1, 0),
        (rosters, ["season", "franchise", "last_key", "first_canon"], 2, 0),
        (roster_names, ["season", "name_key"], 3, 0),
        (rosters, ["season", "last_key", "first_canon"], 10, 0),
        (roster_season, ["name_key"], 4, 1),
        (player_names, ["name_key"], 5, 0),
    ]
    for people, on, tier, offset in tiers:
        unmatched = madden[~madden["row"].isin([m for frame in matches for m in frame["row"]])][keep]
        people = people.drop(
            columns=[
                c
                for c in ("full_name", "first_name", "last_name", "football_name", "person", "team")
                if c in people and c not in on
            ]
        )
        if tier in (2, 10):
            people = people.drop(columns=["name_key"], errors="ignore")
        record(run_tier(unmatched, people, on, tier, claimed, offset))
    fuzzy_people = roster_names[["season", "franchise", "name_key", "group", "suffix", "birth_date", "yamplayer_id"]]
    for on, tier, cutoff in ((["season", "franchise"], 6, 0.80), (["season"], 7, 0.90)):
        unmatched = madden[~madden["row"].isin([m for frame in matches for m in frame["row"]])][keep]
        record(fuzzy_tier(unmatched, fuzzy_people.drop_duplicates(), on, tier, cutoff, claimed))
    initials = roster_names.assign(name_key=roster_names["name_key"].str[0] + " " + roster_names["last_key"])
    initials = initials.rename(columns={"season": "season_ours"})[
        ["season_ours", "name_key", "group", "birth_date", "yamplayer_id"]
    ]
    unmatched = madden[~madden["row"].isin([m for frame in matches for m in frame["row"]])][keep]
    unmatched = unmatched[unmatched["name_key"].str.match(r"^[a-z] ")]  # Only names Madden gives as an initial
    unmatched = unmatched.assign(name_key=unmatched["name_key"].str[0] + " " + unmatched["last_key"])
    record(run_tier(unmatched, initials.drop_duplicates(), ["name_key"], 8, claimed, 1))
    unmatched = madden[~madden["row"].isin([m for frame in matches for m in frame["row"]])][keep]
    same_slot = rosters[["season", "franchise", "last_key", "group", "birth_date", "yamplayer_id"]].drop_duplicates()
    record(
        run_tier(
            unmatched.drop(columns=["name_key"]), same_slot, ["season", "franchise", "last_key", "group"], 9, claimed
        )
    )
    found = pd.concat(matches)
    madden = madden.merge(found, on="row", how="left")
    # A player claimed twice in one edition: the single strongest (lowest-tier) claim keeps him and the
    # rest go back to unmatched; if the strongest tier is tied, every claim goes to review.
    madden["status"] = "matched"
    madden.loc[madden["yamplayer_id"].isna(), "status"] = "unmatched"
    claims = madden.dropna(subset=["yamplayer_id"]).groupby(["edition", "yamplayer_id"])["tier"]
    best = claims.transform("min")
    best_count = (
        madden.loc[best.index]
        .assign(best=best)
        .groupby(["edition", "yamplayer_id"])["tier"]
        .transform(lambda tiers: (tiers == tiers.min()).sum())
    )
    doubled = claims.transform("count") > 1
    weaker = doubled & (madden.loc[best.index, "tier"] > best)
    tied = doubled & (best_count > 1)
    madden.loc[weaker[weaker].index, ["yamplayer_id", "tier", "status"]] = [None, None, "unmatched"]
    madden.loc[tied[tied].index, "status"] = "review"
    return madden


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    connection = duckdb.connect(str(REPO_ROOT / "gridiron_yampylytics.db"), read_only=True)
    roster_table, player_table = load_people(connection)
    connection.close()
    ratings = pd.read_csv(MADDEN_DIR / "madden_ratings.csv", low_memory=False)
    result = match(ratings, roster_table, player_table)
    OUTPUT_DIR.mkdir(exist_ok=True)
    result.drop(columns=["row", "name_key", "last_key", "first_canon", "group"]).to_csv(
        MADDEN_DIR / "madden_matched.csv", index=False
    )
    summary = result.pivot_table(
        index=["season", "edition"], columns="status", values="row", aggfunc="count", fill_value=0
    )
    for tier in range(1, 11):
        summary[f"tier_{tier}"] = result[result["tier"] == tier].groupby(["season", "edition"]).size()
    summary["match_rate"] = (summary["matched"] / summary[["matched", "unmatched", "review"]].sum(axis=1)).round(4)
    summary.fillna(0).reset_index().to_csv(OUTPUT_DIR / "match_summary.csv", index=False)
    identity = ["edition", "season", "franchise", "full_name", "position", "overall", "age"]
    identity = [column for column in identity if column in result]
    result[result["status"] == "unmatched"][identity].sort_values(
        ["season", "overall"], ascending=[True, False]
    ).to_csv(OUTPUT_DIR / "unmatched.csv", index=False)
    result[result["status"] == "review"][[*identity, "yamplayer_id", "tier"]].to_csv(
        OUTPUT_DIR / "review.csv", index=False
    )
    print(summary.fillna(0).astype({"match_rate": float}).to_string())
    total = result["status"].value_counts()
    print(
        f"\nOverall: {total.get('matched', 0)} matched, {total.get('unmatched', 0)} unmatched, "
        f"{total.get('review', 0)} for review ({total.get('matched', 0) / len(result):.1%})"
    )
