-- Seasons each drafted player spent with the franchise that drafted them.
-- A season counts if the player held a counted status (default: active, reserve/IR,
-- game-day inactive, PUP) with that franchise for at least min_weeks weeks that season.
-- No snap requirement, so a QB who sits a year still counts.
--
-- Data notes (see README):
--   - Weekly rosters start in 2002; season-level rosters are used only for earlier seasons.
--   - 2016 week 1 includes offseason roster leftovers (~20 extra players per team who never
--     appear again); min_weeks = 2 filters them out.
CREATE OR REPLACE TEMP TABLE counted_roster_seasons AS
WITH weekly AS (
    SELECT
          rw.season
        , fm.franchise
        , rw.yamplayer_id
        , rw.gsis_id
    FROM nflverse.rosters_weekly AS rw
    JOIN franchise_map AS fm
        ON fm.code = rw.team
    WHERE rw.status = ANY(getvariable('counted_statuses'))
    GROUP BY rw.season, fm.franchise, rw.yamplayer_id, rw.gsis_id
    HAVING count(DISTINCT rw.week) >= getvariable('min_weeks')
)
, season_level AS (
    SELECT
          r.season
        , fm.franchise
        , r.yamplayer_id
        , r.gsis_id
    FROM nflverse.rosters AS r
    JOIN franchise_map AS fm
        ON fm.code = r.team
    WHERE r.status = ANY(getvariable('counted_statuses'))
        AND r.season < (SELECT min(season) FROM nflverse.rosters_weekly)
)
SELECT * FROM weekly
UNION
SELECT * FROM season_level;

-- One row per pick per season with the drafting franchise.
-- season_offset 0 = rookie season. Matched on yamplayer_id, falling back to gsis_id.
CREATE OR REPLACE TEMP TABLE pick_seasons AS
SELECT DISTINCT pick_id, season_offset
FROM (
    SELECT pk.pick_id, rs.season - pk.draft_year AS season_offset
    FROM picks AS pk
    JOIN counted_roster_seasons AS rs
        ON rs.franchise = pk.franchise
        AND rs.yamplayer_id = pk.yamplayer_id
        AND rs.season >= pk.draft_year
    UNION ALL
    SELECT pk.pick_id, rs.season - pk.draft_year AS season_offset
    FROM picks AS pk
    JOIN counted_roster_seasons AS rs
        ON rs.franchise = pk.franchise
        AND rs.gsis_id = pk.gsis_id
        AND rs.season >= pk.draft_year
);
