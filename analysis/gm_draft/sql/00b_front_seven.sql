-- Front-seven roles: edge rusher (ED), interior lineman (DI), off-ball linebacker (LB).
-- Rosters label players by scheme, so a 3-4 pass rusher is an "OLB" and a 3-4 end is a "DE" doing an
-- interior lineman's job. Khalil Mack is listed DL some seasons and LB others for the same job, and
-- the salary market (OverTheCap) pays edge rushers as edge rushers. With front_seven = 'split', every
-- DL/LB player-season gets one of the three roles, from the first source that has him:
--   1. pff       PFF's position (ED / DI / LB) from the players table: one label for his career
--   2. contract  his most common OverTheCap contract position (ED / IDL / LB)
--   3. scheme    his depth-chart spot read through his team's scheme that season (2001-2024):
--                a team listing a nose tackle, inside or left/right outside linebackers most weeks
--                is a 3-4, where outside linebackers rush the edge and ends play inside; otherwise
--                ends rush the edge and outside linebackers are off-ball. Agrees with PFF on 88% of
--                2011-20 starters (the misses are mostly 4-3 SAMs PFF calls edge, like Von Miller).
--   4. scheme_other  his most common scheme role in his other seasons
--   5. label     the roster label itself: DE/EDGE/LEO/RUSH -> ED, DT/NT/DL -> DI, any LB -> LB
-- PFF and contracts cover ~100% of front-seven playing time from 2011, ~60% in 2006-10, ~15% before.
-- front_seven = 'combined' keeps the original DL and LB groups.
CREATE OR REPLACE TEMP TABLE front_seven_player AS
WITH pff AS (
    SELECT yamplayer_id, any_value(pff_position) AS role
    FROM nflverse.players
    WHERE pff_position IN ('ED', 'DI', 'LB') AND yamplayer_id IS NOT NULL
    GROUP BY yamplayer_id
)
, contract AS (
    SELECT p.yamplayer_id, mode(CASE c.position WHEN 'IDL' THEN 'DI' ELSE c.position END) AS role
    FROM nflverse.contracts AS c
    JOIN (SELECT DISTINCT gsis_id, yamplayer_id FROM nflverse.players WHERE gsis_id IS NOT NULL) AS p
        ON p.gsis_id = c.gsis_id
    WHERE c.position IN ('ED', 'IDL', 'LB') AND p.yamplayer_id IS NOT NULL
    GROUP BY p.yamplayer_id
)
SELECT
      coalesce(pff.yamplayer_id, contract.yamplayer_id) AS yamplayer_id
    , coalesce(pff.role, contract.role) AS role
    , CASE WHEN pff.role IS NOT NULL THEN 'pff' ELSE 'contract' END AS source
FROM pff
FULL OUTER JOIN contract
    ON contract.yamplayer_id = pff.yamplayer_id;

CREATE OR REPLACE TEMP TABLE front_seven_season AS
WITH listed AS (
    SELECT season, club_code, week, depth_team, yamplayer_id, clean_position(depth_position) AS pos
    FROM nflverse.depth_charts_legacy
    WHERE formation = 'Defense' AND yamplayer_id IS NOT NULL
)
, scheme AS (
    SELECT season, club_code, avg(CASE WHEN has_34 THEN 1 ELSE 0 END) >= 0.5 AS is_34
    FROM (
        SELECT season, club_code, week
            , bool_or(pos IN ('NT', 'ILB', 'LILB', 'RILB', 'LOLB', 'ROLB')) AS has_34
        FROM listed
        WHERE depth_team = '1'
        GROUP BY season, club_code, week
    )
    GROUP BY season, club_code
)
, weekly AS (
    SELECT l.season, l.yamplayer_id
        , CASE
            WHEN l.pos IN ('NT', 'DT', 'LDT', 'RDT') THEN 'DI'
            WHEN l.pos IN ('DE', 'LDE', 'RDE', 'LE', 'RE') THEN CASE WHEN s.is_34 THEN 'DI' ELSE 'ED' END
            WHEN l.pos IN ('OLB', 'LOLB', 'ROLB') THEN CASE WHEN s.is_34 THEN 'ED' ELSE 'LB' END
            WHEN l.pos IN ('SLB', 'WLB', 'MLB', 'ILB', 'LILB', 'RILB', 'LB') THEN 'LB'
          END AS role
    FROM listed AS l
    JOIN scheme AS s
        ON s.season = l.season AND s.club_code = l.club_code
)
, by_season AS (
    SELECT season, yamplayer_id, mode(role) AS role
    FROM weekly
    WHERE role IS NOT NULL
    GROUP BY season, yamplayer_id
)
SELECT season, yamplayer_id, role, 'scheme' AS source FROM by_season
UNION ALL
SELECT NULL, yamplayer_id, mode(role), 'scheme_other' FROM by_season GROUP BY yamplayer_id;

-- The group for a position label, with the front-seven split applied when it's on.
-- raw_position: any roster / snap / depth / draft label. Unknown players fall back to the label.
CREATE OR REPLACE TEMP MACRO player_group(raw_position, season_, player_id) AS (
    SELECT CASE
        WHEN getvariable('front_seven') <> 'split' OR grp NOT IN ('DL', 'LB') THEN grp
        ELSE coalesce(
              (SELECT fp.role FROM front_seven_player AS fp WHERE fp.yamplayer_id = player_id)
            , (SELECT fs.role FROM front_seven_season AS fs WHERE fs.season = season_ AND fs.yamplayer_id = player_id)
            , (SELECT fs.role FROM front_seven_season AS fs WHERE fs.season IS NULL AND fs.yamplayer_id = player_id)
            , CASE
                WHEN clean_position(raw_position) IN ('DE', 'LDE', 'RDE', 'LE', 'RE', 'END', 'EDGE', 'LEO', 'RUSH', 'JACK', 'J', 'WE', 'WRE')
                    THEN 'ED'
                WHEN grp = 'DL' THEN 'DI'
                ELSE 'LB'
              END
          )
    END
    FROM (SELECT position_group(raw_position) AS grp)
);
