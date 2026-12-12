-- Map every team code used across draft_picks and rosters to one franchise code
-- (current nflverse code), so relocations and alternate abbreviations line up.
-- Example: a player drafted by OAK who later appears on an LV roster stayed with the team.
CREATE OR REPLACE TEMP TABLE franchise_map AS
SELECT code, franchise
FROM (VALUES
      ('ARI', 'ARI'), ('ARZ', 'ARI'), ('CRD', 'ARI')
    , ('ATL', 'ATL')
    , ('BAL', 'BAL'), ('BLT', 'BAL'), ('RAV', 'BAL')
    , ('BUF', 'BUF')
    , ('CAR', 'CAR')
    , ('CHI', 'CHI')
    , ('CIN', 'CIN')
    , ('CLE', 'CLE'), ('CLV', 'CLE')
    , ('DAL', 'DAL')
    , ('DEN', 'DEN')
    , ('DET', 'DET')
    , ('GB', 'GB'), ('GNB', 'GB')
    , ('HOU', 'HOU'), ('HST', 'HOU'), ('HTX', 'HOU')
    , ('IND', 'IND'), ('CLT', 'IND')
    , ('JAX', 'JAX')
    , ('KC', 'KC'), ('KAN', 'KC')
    , ('LA', 'LA'), ('LAR', 'LA'), ('STL', 'LA'), ('SL', 'LA'), ('RAM', 'LA')
    , ('LAC', 'LAC'), ('SD', 'LAC'), ('SDG', 'LAC')
    , ('LV', 'LV'), ('LVR', 'LV'), ('OAK', 'LV'), ('RAI', 'LV')
    , ('MIA', 'MIA')
    , ('MIN', 'MIN')
    , ('NE', 'NE'), ('NWE', 'NE')
    , ('NO', 'NO'), ('NOR', 'NO')
    , ('NYG', 'NYG')
    , ('NYJ', 'NYJ')
    , ('PHI', 'PHI')
    , ('PIT', 'PIT')
    , ('SEA', 'SEA')
    , ('SF', 'SF'), ('SFO', 'SF')
    , ('TB', 'TB'), ('TAM', 'TB')
    , ('TEN', 'TEN'), ('OTI', 'TEN')
    , ('WAS', 'WAS')
) AS t(code, franchise);

-- Position group for any position label used by depth charts, snap counts, or rosters.
-- Combo labels (e.g. 'DE/LB', 'TE/FB') go to their first listed position.
CREATE OR REPLACE TEMP MACRO clean_position(raw_position) AS
    upper(trim(split_part(replace(raw_position, '-', ''), '/', 1)));

CREATE OR REPLACE TEMP MACRO position_group(raw_position) AS (
    SELECT CASE
        WHEN pos IN ('K', 'PK') THEN 'K'
        WHEN pos = 'P' THEN 'P'
        WHEN pos IN ('LS', 'LSB') THEN 'LS'
        WHEN pos = 'QB' THEN 'QB'
        WHEN pos IN ('RB', 'HB', 'FB', 'F', 'RBC') OR pos LIKE 'RB%' THEN 'RB'
        WHEN pos LIKE '%WR%' OR pos IN ('FL', 'SE') THEN 'WR'
        WHEN pos LIKE '%TE' OR pos LIKE 'TE%' OR pos = 'OE' THEN 'TE'
        WHEN pos IN ('LT', 'LG', 'C', 'RG', 'RT', 'T', 'G', 'OT', 'OG', 'OL', 'LOT', 'ROT', 'OC') THEN 'OL'
        WHEN pos IN ('DE', 'DT', 'NT', 'DL', 'LDE', 'RDE', 'LDT', 'RDT', 'LE', 'RE', 'UT', 'NG', 'NOSE', 'N', 'END',
                     'EDGE', 'LEO', 'RUSH', 'JACK', 'J', 'DDE', 'NDT', 'WE', 'WRE', 'DL44') THEN 'DL'
        WHEN pos LIKE '%LB%' OR pos = 'OL B' OR pos IN ('WILL', 'WIL', 'SAM', 'MIKE', 'MO', 'OTTO', 'TED', 'MIL', 'ML', 'WL', 'SL') THEN 'LB'
        WHEN pos LIKE '%CB%' OR pos IN ('NB', 'NKL', 'NICK', 'NICKE', 'DB', 'NDB', 'LCR') THEN 'CB'
        WHEN pos IN ('S', 'SS', 'FS', 'DS', 'WS', 'RS', 'CS') OR pos LIKE 'S4%' THEN 'S'
    END
    FROM (SELECT clean_position(raw_position) AS pos)
);

-- Starters per team per game at each position group, used to define a "typical starter".
-- With front_seven = 'split' (see 00b): edge 2, interior 2, and off-ball linebackers 2 (the
-- nickel-era count, and a 3-4's two inside linebackers once its outside rushers count as edge).
CREATE OR REPLACE TEMP TABLE position_starter_counts AS
SELECT grp, CASE WHEN grp = 'LB' AND getvariable('front_seven') = 'split' THEN 2 ELSE starters END AS starters
FROM (VALUES
      ('QB', 1), ('RB', 1), ('WR', 3), ('TE', 1), ('OL', 5)
    , ('DL', 4), ('LB', 3), ('CB', 3), ('S', 2), ('K', 1), ('P', 1), ('LS', 1)
    , ('ED', 2), ('DI', 2)
) AS t(grp, starters);
