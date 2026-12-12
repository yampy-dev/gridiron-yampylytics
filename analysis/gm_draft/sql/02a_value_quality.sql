-- value measure (the one season value, PLAN.md D4): playing time x quality, then the salary weight (02b).
--   pt:       playing time, 1.0 = a typical starter at his position (the plays measure, unweighted;
--             depth-chart levels before snap counts exist)
--   quality:  how good he was when on the field, 1.0 = an average starter at his position that season,
--             0 = replacement level. The average of Madden and a second opinion:
--               q_madden: launch rating re-graded within our position groups: (rating - 10th percentile)
--                         / (average starter's rating - 10th percentile), per season and group
--               q_av:     AV per unit of playing time over his stint with the team that drafted him,
--                         vs the median at his position (drafting team only: AV after that is a
--                         weighted career remainder, not per-season, so it isn't trusted yet)
--               q_epa:    QBs only: EPA above a backup per play, vs starting QBs' rate that season
--                         (for RB/WR/TE per-play EPA barely agrees with anything else: corr 0.04-0.16)
--             Second opinion order: AV on the drafting team, else EPA (QBs), else Madden alone.
--             quality = 'madden' uses Madden alone everywhere.
--   value = pt x quality: "how good he was, adjusted for whether he made the field".
-- Every quality reading is capped at quality_cap (small-sample blowups).
CREATE OR REPLACE TEMP TABLE value_playing_time AS
SELECT season, franchise, yamplayer_id, any_value(gsis_id) AS gsis_id, max(value) AS pt
FROM (
    SELECT season, franchise, yamplayer_id, gsis_id, value
    FROM depth_seasons
    WHERE season < (SELECT min(season) FROM plays_seasons)
    UNION ALL
    SELECT season, franchise, yamplayer_id, gsis_id, value
    FROM plays_seasons
)
WHERE getvariable('measure') = 'value'
    AND yamplayer_id IS NOT NULL
GROUP BY season, franchise, yamplayer_id;

CREATE OR REPLACE TEMP TABLE value_seasons_base AS
SELECT vpt.*, coalesce(ppw.grp, career.grp, 'OTHER') AS grp, coalesce(ppw.weight, career.weight, 1.0) AS weight
FROM value_playing_time AS vpt
LEFT JOIN player_position_weight AS ppw
    ON ppw.season = vpt.season AND ppw.franchise = vpt.franchise AND ppw.yamplayer_id = vpt.yamplayer_id
LEFT JOIN player_position_weight AS career
    ON career.season IS NULL AND career.yamplayer_id = vpt.yamplayer_id;

-- Madden: filled seasons (holes, edges) carry a z within Madden's own group; turn it back into an
-- overall on that edition's scale (nearest edition for seasons with none, 2024-25) so every season
-- can be re-graded within our groups.
CREATE OR REPLACE TEMP TABLE value_madden AS
WITH scale AS (
    SELECT season, grp AS mgroup, avg(overall) AS mean, stddev_samp(overall) AS sd
    FROM madden_ratings
    WHERE fill_type = 'rated'
    GROUP BY season, grp
)
, nearest AS (
    SELECT m.season, m.yamplayer_id, any_value(m.fill_type) AS fill_type
        , any_value(m.overall) AS overall, any_value(m.z) AS z
        , arg_min(s.mean, abs(s.season - m.season) * 2 + (s.season > m.season)::INTEGER) AS mean
        , arg_min(s.sd, abs(s.season - m.season) * 2 + (s.season > m.season)::INTEGER) AS sd
    FROM madden_ratings AS m
    JOIN scale AS s
        ON s.mgroup = m.grp
    GROUP BY m.season, m.yamplayer_id
)
, rated_seasons AS (
    SELECT DISTINCT season FROM madden_ratings WHERE fill_type = 'rated'
)
, graded AS (
    SELECT
          b.season
        , b.franchise
        , b.yamplayer_id
        , b.grp
        , b.pt
        , n.fill_type
        , coalesce(n.overall, n.z * n.sd + n.mean) AS rating
        , n.fill_type = 'rated' OR (rs.season IS NULL AND n.z IS NOT NULL) AS sets_bar  -- 2024-25: filled ratings set the bar
    FROM value_seasons_base AS b
    LEFT JOIN nearest AS n
        ON n.season = b.season AND n.yamplayer_id = b.yamplayer_id
    LEFT JOIN rated_seasons AS rs
        ON rs.season = b.season
)
, bars AS (
    SELECT
          season
        , grp
        , quantile_cont(rating, 0.10) FILTER (WHERE sets_bar) AS floor
        , avg(rating) FILTER (WHERE sets_bar AND pt >= 0.75) AS starter
    FROM graded
    GROUP BY season, grp
)
SELECT
      g.season
    , g.franchise
    , g.yamplayer_id
    , CASE
        WHEN g.fill_type = 'never_rated' THEN 0.0  -- Never in any edition: replacement level
        ELSE least(greatest((g.rating - b.floor) / nullif(b.starter - b.floor, 0), 0), getvariable('quality_cap'))
      END AS q_madden
FROM graded AS g
LEFT JOIN bars AS b
    ON b.season = g.season AND b.grp = g.grp;

-- AV: drafted players only, stint with the drafting team (dr_av; career w_av for draft-day trades,
-- whose PFR "drafting team" held him a day). Needs 0.5 seasons of playing time over the stint, and a
-- draft year we have playing time for (else his AV would be spread over only part of the stint).
CREATE OR REPLACE TEMP TABLE value_av AS
WITH drafted AS (
    SELECT
          dp.yamplayer_id
        , any_value(coalesce(ddt.new_franchise, fm.franchise)) AS draft_team
        , any_value(coalesce(CASE WHEN ddt.pick_id IS NULL THEN dp.dr_av ELSE dp.w_av END, 0)) AS stint_av
    FROM nflverse.draft_picks AS dp
    JOIN franchise_map AS fm
        ON fm.code = dp.team
    LEFT JOIN draft_day_trades AS ddt
        ON ddt.pick_id = dp.season * 1000 + dp.pick
    WHERE dp.yamplayer_id IS NOT NULL
        AND dp.season >= (SELECT min(season) FROM value_seasons_base)
    GROUP BY dp.yamplayer_id
)
, stints AS (
    SELECT b.yamplayer_id, any_value(b.grp) AS grp, any_value(d.stint_av) AS stint_av, sum(b.pt) AS stint_pt
    FROM value_seasons_base AS b
    JOIN drafted AS d
        ON d.yamplayer_id = b.yamplayer_id AND d.draft_team = b.franchise
    GROUP BY b.yamplayer_id
)
, norm AS (
    SELECT grp, median(stint_av / stint_pt) AS rate
    FROM stints
    WHERE stint_pt >= 3
    GROUP BY grp
)
SELECT b.season, b.franchise, b.yamplayer_id
    , least((s.stint_av / s.stint_pt) / n.rate, getvariable('quality_cap')) AS q_av
FROM value_seasons_base AS b
JOIN drafted AS d
    ON d.yamplayer_id = b.yamplayer_id AND d.draft_team = b.franchise
JOIN stints AS s
    ON s.yamplayer_id = b.yamplayer_id
JOIN norm AS n
    ON n.grp = s.grp
WHERE s.stint_pt >= 0.5;

-- EPA (QBs): per-play EPA above a backup vs starting QBs' rate that season; 100+ plays to count.
CREATE OR REPLACE TEMP TABLE value_epa AS
WITH norm AS (
    SELECT season, grp, sum(epa_above_backup) / sum(plays) AS rate
    FROM skill_epa_parts
    WHERE is_starter
    GROUP BY season, grp
)
SELECT p.season, p.franchise, p.yamplayer_id
    , least(greatest((p.epa_above_backup / p.plays) / n.rate, 0), getvariable('quality_cap')) AS q_epa
FROM skill_epa_parts AS p
JOIN norm AS n
    ON n.season = p.season AND n.grp = p.grp
WHERE p.grp = 'QB'
    AND p.plays >= 100;

CREATE OR REPLACE TEMP TABLE value_seasons AS
WITH ingredients AS (
    SELECT
          b.*
        , m.q_madden
        , a.q_av
        , e.q_epa
        , CASE
            WHEN getvariable('quality') = 'madden' THEN NULL
            WHEN a.q_av IS NOT NULL THEN 'av'
            WHEN e.q_epa IS NOT NULL THEN 'epa'
          END AS second_source
    FROM value_seasons_base AS b
    LEFT JOIN value_madden AS m
        ON m.season = b.season AND m.franchise = b.franchise AND m.yamplayer_id = b.yamplayer_id
    LEFT JOIN value_av AS a
        ON a.season = b.season AND a.franchise = b.franchise AND a.yamplayer_id = b.yamplayer_id
    LEFT JOIN value_epa AS e
        ON e.season = b.season AND e.franchise = b.franchise AND e.yamplayer_id = b.yamplayer_id
)
, combined AS (
    SELECT
          i.*
        , CASE i.second_source WHEN 'av' THEN i.q_av WHEN 'epa' THEN i.q_epa END AS q_second
    FROM ingredients AS i
)
, rated AS (
    SELECT
          c.*
        , coalesce(CASE
            WHEN c.q_second IS NULL THEN c.q_madden
            ELSE (coalesce(c.q_madden, c.q_second) + c.q_second) / 2
          END, 0) AS quality
    FROM combined AS c
)
SELECT r.*, r.pt * r.quality AS value
FROM rated AS r;
