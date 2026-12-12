-- Playing-time measures, in units of "a typical starter at his position" (1.0) per season.
--   depth: depth-chart level each week x how much that level plays at that position (2001+)
--   plays: actual snaps (offense + defense + special teams, every play counted equally) divided by a
--          typical starter's snaps at his position that season, from 2013; depth fills earlier seasons
-- Weeks on the roster without playing time (IR, inactive, not on the chart) earn reserve_weight:
-- what an active player who isn't on the depth chart typically plays. GMs still get some credit
-- for injured players, since injuries are mostly out of their hands.
-- With position_normalize = false, everything is relative to the average starter across all
-- positions instead (so a starting RB is worth less than a starting tackle).

-- Snaps per player per game (2013+)
CREATE OR REPLACE TEMP TABLE game_plays AS
SELECT
      sc.season
    , sc.week
    , fm.franchise
    , sc.game_id
    , sc.yamplayer_id
    , player_group(sc.position, sc.season, sc.yamplayer_id) AS grp
    , coalesce(sc.offense_snaps, 0) + coalesce(sc.defense_snaps, 0) + coalesce(sc.st_snaps, 0) AS plays
FROM nflverse.snap_counts AS sc
JOIN franchise_map AS fm
    ON fm.code = sc.team
WHERE sc.game_type = 'REG'
    AND sc.yamplayer_id IS NOT NULL;

-- A typical starter's plays per game, by position group and season (top N per team-game).
-- grp = 'ALL' is the average across every position's starters, used when not normalizing.
CREATE OR REPLACE TEMP TABLE typical_starter_plays AS
WITH ranked AS (
    SELECT
          gp.*
        , row_number() OVER (PARTITION BY gp.game_id, gp.franchise, gp.grp ORDER BY gp.plays DESC) AS position_rank
    FROM game_plays AS gp
)
, starters AS (
    SELECT r.season, r.grp, r.plays
    FROM ranked AS r
    JOIN position_starter_counts AS psc
        ON psc.grp = r.grp
        AND r.position_rank <= psc.starters
)
SELECT season, grp, avg(plays) AS typical_plays FROM starters GROUP BY season, grp
UNION ALL
SELECT season, 'ALL', avg(plays) FROM starters WHERE grp NOT IN ('K', 'P', 'LS') GROUP BY season;

-- Depth chart entries: one row per player per team-period (week through 2024, snapshot after)
-- with position group and depth level (1 = starter, capped at 3).
CREATE OR REPLACE TEMP TABLE depth_entries AS
WITH legacy AS (
    SELECT
          dc.season
        , fm.franchise
        , dc.week::VARCHAR AS period
        , dc.week
        , dc.yamplayer_id
        , dc.gsis_id
        , coalesce(player_group(dc.depth_position, dc.season, dc.yamplayer_id), player_group(dc.position, dc.season, dc.yamplayer_id)) AS grp
        , least(dc.depth_team, 3) AS lvl
    FROM nflverse.depth_charts_legacy AS dc
    JOIN franchise_map AS fm
        ON fm.code = dc.club_code
    WHERE dc.game_type = 'REG'
        AND (dc.formation IN ('Offense', 'Defense') OR dc.depth_position IN ('K', 'PK', 'P', 'LS'))
)
, modern AS (
    SELECT
          CASE WHEN month(dc.dt) >= 8 THEN year(dc.dt) ELSE year(dc.dt) - 1 END AS season
        , fm.franchise
        , CAST(dc.dt AS DATE)::VARCHAR AS period
        , NULL::BIGINT AS week
        , dc.yamplayer_id
        , dc.gsis_id
        , player_group(dc.pos_abb, CASE WHEN month(dc.dt) >= 8 THEN year(dc.dt) ELSE year(dc.dt) - 1 END, dc.yamplayer_id) AS grp
        , least(dense_rank() OVER (PARTITION BY dc.team, dc.dt, dc.pos_grp, dc.pos_slot ORDER BY dc.pos_rank), 3) AS lvl
    FROM nflverse.depth_charts_modern AS dc
    JOIN franchise_map AS fm
        ON fm.code = dc.team
    WHERE month(dc.dt) >= 9 OR (month(dc.dt) = 1 AND day(dc.dt) <= 7)
)
SELECT * FROM legacy WHERE grp IS NOT NULL AND yamplayer_id IS NOT NULL
UNION ALL
SELECT * FROM modern WHERE grp IS NOT NULL AND yamplayer_id IS NOT NULL;

-- Weekly roster presence with counted statuses (who was on the team, healthy or not)
CREATE OR REPLACE TEMP TABLE roster_weeks AS
SELECT DISTINCT
      rw.season
    , rw.week
    , fm.franchise
    , rw.yamplayer_id
    , rw.gsis_id
    , player_group(rw.position, rw.season, rw.yamplayer_id) AS grp
    , rw.status
FROM nflverse.rosters_weekly AS rw
JOIN franchise_map AS fm
    ON fm.code = rw.team
WHERE rw.game_type = 'REG'
    AND rw.status = ANY(getvariable('counted_statuses'))
    AND rw.yamplayer_id IS NOT NULL;

-- Depth weights learned from 2013-2024, where weekly depth charts and snap counts overlap:
-- how much each depth level plays, relative to a starter (at the same position, if normalizing).
-- A backup is never worth more than a starter (capped at 1). Backup K/P/LS are listed too rarely
-- to measure, so they get the reserve weight.
-- grp = 'RESERVE': learned from active (game-day) players who aren't on the depth chart; applied
-- to them and also to IR and inactive weeks.
CREATE OR REPLACE TEMP TABLE depth_weights AS
WITH player_weeks AS (
    SELECT season, week, franchise, yamplayer_id, arg_min(grp, lvl) AS grp, min(lvl) AS lvl
    FROM depth_entries
    WHERE week IS NOT NULL AND season BETWEEN 2013 AND 2024 AND yamplayer_id IS NOT NULL
    GROUP BY season, week, franchise, yamplayer_id
)
, level_plays AS (
    SELECT pw.grp, pw.lvl, avg(coalesce(gp.plays, 0)) AS avg_plays
    FROM player_weeks AS pw
    LEFT JOIN game_plays AS gp
        ON gp.season = pw.season AND gp.week = pw.week AND gp.yamplayer_id = pw.yamplayer_id
    GROUP BY pw.grp, pw.lvl
)
, all_starter_plays AS (
    SELECT avg(avg_plays) AS avg_plays FROM level_plays WHERE lvl = 1 AND grp NOT IN ('K', 'P', 'LS')
)
, reserve_plays AS (
    SELECT avg(coalesce(gp.plays, 0)) AS avg_plays
    FROM roster_weeks AS rw
    LEFT JOIN game_plays AS gp
        ON gp.season = rw.season AND gp.week = rw.week AND gp.yamplayer_id = rw.yamplayer_id
    WHERE rw.season BETWEEN 2013 AND 2024
        AND rw.status IN ('ACT', 'INA')
        AND rw.grp NOT IN ('K', 'P', 'LS')
        AND NOT EXISTS (
            SELECT 1 FROM player_weeks AS pw
            WHERE pw.season = rw.season AND pw.week = rw.week AND pw.yamplayer_id = rw.yamplayer_id
        )
)
, reserve_weight AS (
    SELECT rp.avg_plays / asp.avg_plays AS weight
    FROM reserve_plays AS rp
    CROSS JOIN all_starter_plays AS asp
)
SELECT
      lp.grp
    , lp.lvl
    , CASE
        WHEN lp.lvl > 1 AND lp.grp IN ('K', 'P', 'LS') THEN (SELECT weight FROM reserve_weight)
        ELSE least(
              lp.avg_plays / CASE WHEN getvariable('position_normalize') THEN starter.avg_plays ELSE asp.avg_plays END
            , CASE WHEN lp.lvl > 1 THEN 1.0 ELSE 99 END
          )
      END AS weight
FROM level_plays AS lp
JOIN level_plays AS starter
    ON starter.grp = lp.grp AND starter.lvl = 1
CROSS JOIN all_starter_plays AS asp
UNION ALL
SELECT 'RESERVE', 0, weight
FROM reserve_weight;

-- depth measure: per season, average weight over the team's periods, plus reserve credit for
-- the share of the season on the roster but off the depth chart.
CREATE OR REPLACE TEMP TABLE depth_seasons AS
WITH period_weight AS (
    SELECT de.season, de.franchise, de.period, de.yamplayer_id, any_value(de.gsis_id) AS gsis_id, max(dw.weight) AS weight
    FROM depth_entries AS de
    JOIN depth_weights AS dw
        ON dw.grp = de.grp AND dw.lvl = de.lvl
    GROUP BY de.season, de.franchise, de.period, de.yamplayer_id
)
, team_periods AS (
    SELECT season, franchise, count(DISTINCT period) AS total_periods
    FROM depth_entries
    GROUP BY season, franchise
)
, chart AS (
    SELECT
          pw.season
        , pw.franchise
        , pw.yamplayer_id
        , any_value(pw.gsis_id) AS gsis_id
        , sum(pw.weight) / any_value(tp.total_periods) AS chart_value
        , count(*) / any_value(tp.total_periods) AS chart_presence
    FROM period_weight AS pw
    JOIN team_periods AS tp
        ON tp.season = pw.season AND tp.franchise = pw.franchise
    GROUP BY pw.season, pw.franchise, pw.yamplayer_id
)
, team_weeks AS (
    SELECT season, franchise, count(DISTINCT week) AS total_weeks
    FROM roster_weeks
    GROUP BY season, franchise
)
, roster_share AS (
    -- Weekly rosters start in 2002; earlier seasons count a season-roster player as there all year
    SELECT rw.season, rw.franchise, rw.yamplayer_id, any_value(rw.gsis_id) AS gsis_id, count(DISTINCT rw.week) / any_value(tw.total_weeks) AS share
    FROM roster_weeks AS rw
    JOIN team_weeks AS tw
        ON tw.season = rw.season AND tw.franchise = rw.franchise
    GROUP BY rw.season, rw.franchise, rw.yamplayer_id
    UNION ALL
    SELECT r.season, fm.franchise, r.yamplayer_id, any_value(r.gsis_id), 1.0
    FROM nflverse.rosters AS r
    JOIN franchise_map AS fm
        ON fm.code = r.team
    WHERE r.status = ANY(getvariable('counted_statuses'))
        AND r.season < (SELECT min(season) FROM nflverse.rosters_weekly)
    GROUP BY r.season, fm.franchise, r.yamplayer_id
)
, reserve AS (
    SELECT weight FROM depth_weights WHERE grp = 'RESERVE'
)
SELECT
      coalesce(c.season, rs.season) AS season
    , coalesce(c.franchise, rs.franchise) AS franchise
    , coalesce(c.yamplayer_id, rs.yamplayer_id) AS yamplayer_id
    , coalesce(c.gsis_id, rs.gsis_id) AS gsis_id
    , coalesce(c.chart_value, 0)
        + (SELECT weight FROM reserve) * greatest(0, coalesce(rs.share, 0) - coalesce(c.chart_presence, 0)) AS value
FROM chart AS c
FULL OUTER JOIN roster_share AS rs
    ON rs.season = c.season AND rs.franchise = c.franchise AND rs.yamplayer_id = c.yamplayer_id;

-- plays measure (2013+): each game's plays over a typical starter's (capped at plays_cap), plus
-- reserve credit for roster weeks with no snaps, averaged over the team's games.
CREATE OR REPLACE TEMP TABLE plays_seasons AS
WITH game_value AS (
    SELECT
          gp.season
        , gp.week
        , gp.franchise
        , gp.yamplayer_id
        , least(
              gp.plays / CASE WHEN getvariable('position_normalize') THEN coalesce(tsp.typical_plays, tsa.typical_plays) ELSE tsa.typical_plays END
            , getvariable('plays_cap')
          ) AS value
    FROM game_plays AS gp
    LEFT JOIN typical_starter_plays AS tsp
        ON tsp.season = gp.season AND tsp.grp = gp.grp
    JOIN typical_starter_plays AS tsa
        ON tsa.season = gp.season AND tsa.grp = 'ALL'
)
, team_games AS (
    SELECT season, franchise, count(DISTINCT game_id) AS games
    FROM game_plays
    GROUP BY season, franchise
)
, idle_weeks AS (
    -- On the roster that week but no snaps (IR, inactive, healthy scratch)
    SELECT rw.season, rw.franchise, rw.yamplayer_id, count(DISTINCT rw.week) AS weeks
    FROM roster_weeks AS rw
    WHERE rw.season >= (SELECT min(season) FROM game_plays)
        AND NOT EXISTS (
            SELECT 1 FROM game_plays AS gp
            WHERE gp.season = rw.season AND gp.week = rw.week AND gp.yamplayer_id = rw.yamplayer_id
        )
    GROUP BY rw.season, rw.franchise, rw.yamplayer_id
)
, played AS (
    SELECT season, franchise, yamplayer_id, sum(value) AS game_value_total
    FROM game_value
    GROUP BY season, franchise, yamplayer_id
)
SELECT
      coalesce(p.season, iw.season) AS season
    , coalesce(p.franchise, iw.franchise) AS franchise
    , coalesce(p.yamplayer_id, iw.yamplayer_id) AS yamplayer_id
    , NULL::VARCHAR AS gsis_id
    , (coalesce(p.game_value_total, 0)
        + (SELECT weight FROM depth_weights WHERE grp = 'RESERVE') * coalesce(iw.weeks, 0)) / tg.games AS value
FROM played AS p
FULL OUTER JOIN idle_weeks AS iw
    ON iw.season = p.season AND iw.franchise = p.franchise AND iw.yamplayer_id = p.yamplayer_id
JOIN team_games AS tg
    ON tg.season = coalesce(p.season, iw.season) AND tg.franchise = coalesce(p.franchise, iw.franchise);
