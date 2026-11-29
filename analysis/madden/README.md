# Madden ratings

EA's Madden NFL launch ratings for every player, one snapshot per season, linked to `yamplayer_id`.
The goal is a quality grade for every position (OL and DBs included) across most of our range.
This is the prototype; once it's proven it becomes a regular loader.

## Run it

```bash
uv run python analysis/madden/fetch_madden.py --list                  # what each edition offers
uv run python analysis/madden/fetch_madden.py                         # one-time download → data/madden/raw/
uv run --with openpyxl --with xlrd python analysis/madden/combine_madden.py   # → data/madden/madden_ratings.csv
uv run python analysis/madden/match_madden.py                         # → data/madden/madden_matched.csv + output/
uv run python analysis/madden/madden_values.py                        # → data/madden/madden_player_seasons.csv
uv run python analysis/gm_draft/run.py --measure madden               # the GM measure (see gm_draft README)
```

Raw files and the combined tables are gitignored (`data/madden/`). `sources.csv` logs every
download (URL, size, time) so the data can be traced and re-fetched.

## Source and coverage

[maddenratings.net](https://www.maddenratings.net/) (formerly maddenratings.weebly.com) posts EA's
ratings as spreadsheets: one full-league file per edition, or 32 team files for 2003, 2005 and 06–12.

| Seasons | Editions | Notes |
|---|---|---|
| 2001–2023 | Madden 2002 – Madden 24 | Launch rosters. Madden 22 (2021 season) only has the end-of-season roster |
| 2026 | Madden 27 | Launch roster |
| Missing | 1999–2000, 2024–2025 | Madden 2000/2001 pages have no files; Madden 25 (2024) and 26 aren't on the site (EA's own site is the fallback) |

- Edition → season: Madden NN launches in August for the season that starts that fall (Madden 2004 = 2003 season).
- Madden NFL 25 (2013) is the 2014 edition, on the site's `madden-nfl-14` page.
- Columns vary a lot by edition. Every edition has name, team, position and overall; age, jersey,
  birthdate and college come and go (birthdates only from Madden 18 on). There are no long snappers.
- Madden 13, 25 (2013), 15 and 16 also have ~20 weekly in-season updates each (not downloaded yet).

## Matching to yamplayer_id

Madden has no player IDs, so each row is matched against our rosters (season and weekly) and the
all-time player table, most certain tier first. A row only matches when exactly one player fits.

| Tier | Rule | Typical case |
|---|---|---|
| 1 | Same season + team, same name (full, first + last, or football name + last) | Most players |
| 2 | Same season + team, last name + equivalent first name (Mike = Michael) | Nicknames |
| 3 | Same season, any team, same name | Moved after Madden's roster was set |
| 4 | Seasons ±1, any team, same name | Camp bodies, late signings |
| 5 | All-time player table, same name, career covering the season | Never on a regular-season roster |
| 6 | Same season + team, near-identical spelling | Madden typos ("Londom Fletcher") |
| 7 | Same season, any team, near-identical spelling | Typos + moved |
| 8 | First initial + last name, seasons ±1 | Madden 2004 free agents ("S.Gilbert") |
| 9 | Same season + team + position group, same last name | Beanie = Chris Wells, Pacman = Adam Jones |

- **Checks:** position group must fit (DL/LB, RB/TE count as compatible) and age must fit:
  within 5 years for tier 2, 2.5 for tiers 3+ (some editions' ages are years stale, and Madden's
  birthdates are sometimes off by days or a year). Tier 1 skips both: an exact name on the same
  team that season is stronger than Madden's labels.
- **Aliases:** `name_aliases.csv` maps name changes no rule can catch (London Fletcher-Baker,
  Domanick Davis → Williams, Chad Ochocinco), applied before matching. Hand-kept, like the draft GM
  overrides.
- **Double claims:** if two rows of one edition land on the same player, the single strongest tier
  keeps him and the rest go back to unmatched; ties go to `output/review.csv`.

## Results

- **98.0% of Madden rows matched** (48,861 of 49,880); 1,013 unmatched (mostly low-rated camp bodies,
  ambiguous initials like "D.Jones", and namesakes), 6 for review. Per edition: `output/match_summary.csv`.
- **Checks:** of 27,377 matches with an age on both sides, none is off by more than 6 years, and the
  16 over 3 are all exact name + team + season (Madden's ages are wrong, e.g. Jason Garrett at 29).
  Across 11,700 consecutive-edition pairs, no matched player's age jumps by more than 2 extra years.
- **Coverage of our drafted players' roster seasons: 92.7%** (round 1: 97.5%, round 7: 82%). The gap
  is mostly structural: Madden's launch roster is the August 53-man roster, while ours includes
  in-season signings and IR (Adrian Peterson to Washington in 2018, Marshawn Lynch's 2019 return).

## Standardized values and gap-filling (`madden_values.py`)

- **z:** each overall becomes standard deviations from the average at his position in that edition
  (fullbacks apart from tailbacks; long snappers graded against snappers, using our player table's
  position since Madden files them under C, TE or FB). Raw overall drifts across editions and
  isn't comparable across positions. A percentile version is kept as a check.
- **Every roster player-season 2000–2026 gets a value**, flagged by how:

| fill_type | Rule | Holdout check (hide 10% of real ratings, refill) |
|---|---|---|
| rated | Madden rated him that season | — |
| hole | Rated before and after: interpolated | 0.92 correlation, mean miss 0.29 SD |
| edge | One side only (rookie years, 2000, 2024–25): nearest rating + typical yearly change at his experience level | 0.81 correlation, mean miss 0.43 SD |
| never_rated | Never in any edition: replacement level (10th percentile at his position) | Can't be held out |
| ls_average | A long snapper never rated: average snapper (older editions don't rate snappers at all) | — |

Guessing the position average misses by 0.80 SD, so both fills carry real information. The
learned aging curve: about +0.28 SD in year 2, +0.23 in year 3, flat around years 5–6, declining
after year 8.

- **Drafted players:** 92.8% of their roster seasons are rated directly (round 1: 97.5%, round 7:
  82%); the rest are filled and flagged. Early editions (Madden 2002–12) are missing 20–97 drafted
  rookies each, so rookie years are the most common fill.
