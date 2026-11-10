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
