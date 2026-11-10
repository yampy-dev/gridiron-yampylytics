-- What a player gave a franchise each season, under the chosen measure (variable `measure`):
--   'roster':  1 if he held a counted status (default: active, reserve/IR, game-day inactive, PUP)
--              with that franchise for at least min_weeks weeks. No snap requirement, so a QB who
--              sits a year still counts.
--   'starter': his share of the season as a starter (0-1), from depth charts. Offense, defense,
--              K, P and LS count; returners and holders don't.
--
-- Data notes (see README):
--   - Weekly rosters start in 2002; season-level rosters are used only for earlier seasons.
--   - 2016 week 1 includes offseason roster leftovers (~20 extra players per team who never
--     appear again); min_weeks = 2 filters them out.
--   - Depth charts start in 2001 (none for 2000). Through 2024 they are weekly game-day charts;
--     from 2025 they are dated snapshots, where the starter is the top-ranked player in each slot.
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

-- Starter share per player, franchise and season.
CREATE OR REPLACE TEMP TABLE starter_seasons AS
WITH legacy_weeks AS (
    -- Weekly game-day depth charts (through 2024), regular season only
    SELECT
          dc.season
        , fm.franchise
        , dc.week
        , dc.yamplayer_id
        , dc.gsis_id
        , dc.depth_team = 1
            AND (dc.formation IN ('Offense', 'Defense') OR dc.depth_position IN ('K', 'PK', 'P', 'LS')) AS is_starter
    FROM nflverse.depth_charts_legacy AS dc
    JOIN franchise_map AS fm
        ON fm.code = dc.club_code
    WHERE dc.game_type = 'REG'
)
, modern_ranked AS (
    -- Dated snapshots (2025+). Ranks are per position, so the starter is the best rank in each slot.
    SELECT
          CASE WHEN month(dc.dt) >= 8 THEN year(dc.dt) ELSE year(dc.dt) - 1 END AS season
        , fm.franchise
        , CAST(dc.dt AS DATE) AS snapshot_date
        , dc.yamplayer_id
        , dc.gsis_id
        , dc.pos_grp
        , dc.pos_abb
        , dc.pos_rank = min(dc.pos_rank) OVER (PARTITION BY dc.team, dc.dt, dc.pos_grp, dc.pos_slot) AS top_of_slot
    FROM nflverse.depth_charts_modern AS dc
    JOIN franchise_map AS fm
        ON fm.code = dc.team
    -- Regular season window: September through the first week of January
    WHERE month(dc.dt) >= 9 OR (month(dc.dt) = 1 AND day(dc.dt) <= 7)
)
, modern_snapshots AS (
    SELECT
          season
        , franchise
        , snapshot_date
        , yamplayer_id
        , gsis_id
        , top_of_slot AND (pos_grp <> 'Special Teams' OR pos_abb IN ('K', 'PK', 'P', 'LS')) AS is_starter
    FROM modern_ranked
)
, periods AS (
    -- One row per player per team-week (legacy) or team-snapshot (modern)
    SELECT season, franchise, week::VARCHAR AS period, yamplayer_id, gsis_id, is_starter FROM legacy_weeks
    UNION ALL
    SELECT season, franchise, snapshot_date::VARCHAR, yamplayer_id, gsis_id, is_starter FROM modern_snapshots
)
, team_periods AS (
    SELECT season, franchise, count(DISTINCT period) AS total_periods
    FROM periods
    GROUP BY season, franchise
)
SELECT
      p.season
    , p.franchise
    , p.yamplayer_id
    , p.gsis_id
    , count(DISTINCT p.period) FILTER (WHERE p.is_starter) / any_value(tp.total_periods) AS starter_share
FROM periods AS p
JOIN team_periods AS tp
    ON tp.season = p.season
    AND tp.franchise = p.franchise
GROUP BY p.season, p.franchise, p.yamplayer_id, p.gsis_id
HAVING count(DISTINCT p.period) FILTER (WHERE p.is_starter) > 0;

-- The measure everything downstream uses: value a player gave a franchise in a season.
CREATE OR REPLACE TEMP TABLE player_season_value AS
SELECT season, franchise, yamplayer_id, gsis_id, 1.0 AS value
FROM counted_roster_seasons
WHERE getvariable('measure') = 'roster'
UNION ALL
SELECT season, franchise, yamplayer_id, gsis_id, starter_share AS value
FROM starter_seasons
WHERE getvariable('measure') = 'starter';

-- Value per pick per season with the drafting franchise.
-- season_offset 0 = rookie season. Matched on yamplayer_id, falling back to gsis_id.
CREATE OR REPLACE TEMP TABLE pick_seasons AS
SELECT pick_id, season_offset, max(value) AS value
FROM (
    SELECT pk.pick_id, sv.season - pk.draft_year AS season_offset, sv.value
    FROM picks AS pk
    JOIN player_season_value AS sv
        ON sv.franchise = pk.franchise
        AND sv.yamplayer_id = pk.yamplayer_id
        AND sv.season >= pk.draft_year
    UNION ALL
    SELECT pk.pick_id, sv.season - pk.draft_year AS season_offset, sv.value
    FROM picks AS pk
    JOIN player_season_value AS sv
        ON sv.franchise = pk.franchise
        AND sv.gsis_id = pk.gsis_id
        AND sv.season >= pk.draft_year
)
GROUP BY pick_id, season_offset;
