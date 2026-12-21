-- The measure everything downstream uses: value a player gave a franchise in a season.
--   roster  (02): 1 per season on the roster
--   starter (02): share of the season as a starter
--   depth   (02a): depth level x how much that level plays at his position
--   plays   (02a): actual snaps vs a typical starter at his position (2013+), depth before that
--   skill_epa (02a_skill_epa): EPA above a backup, scaled by position (QB/RB/WR/TE picks only)
--   madden  (02a_madden): Madden rating above replacement at his position, per roster season
--   value   (02a_value_quality): the one season value, playing time x quality (Madden + AV/EPA)
--   season_av (02a_season_av): PFR's Approximate Value for the season with that team, as is
-- Then multiplied by his position's market weight (02a_position_value; 1 when position_value = none).
CREATE OR REPLACE TEMP TABLE player_season_value AS
WITH base AS (
SELECT season, franchise, yamplayer_id, gsis_id, 1.0 AS value
FROM counted_roster_seasons
WHERE getvariable('measure') = 'roster'
UNION ALL
SELECT season, franchise, yamplayer_id, gsis_id, starter_share AS value
FROM starter_seasons
WHERE getvariable('measure') = 'starter'
UNION ALL
SELECT season, franchise, yamplayer_id, gsis_id, value
FROM depth_seasons
WHERE getvariable('measure') = 'depth'
UNION ALL
SELECT season, franchise, yamplayer_id, gsis_id, value
FROM depth_seasons
WHERE getvariable('measure') = 'plays'
    AND season < (SELECT min(season) FROM plays_seasons)
UNION ALL
SELECT season, franchise, yamplayer_id, gsis_id, value
FROM plays_seasons
WHERE getvariable('measure') = 'plays'
UNION ALL
SELECT season, franchise, yamplayer_id, gsis_id, value
FROM skill_epa_seasons
WHERE getvariable('measure') = 'skill_epa'
UNION ALL
SELECT season, franchise, yamplayer_id, gsis_id, value
FROM madden_seasons
UNION ALL
SELECT season, franchise, yamplayer_id, gsis_id, value
FROM value_seasons
UNION ALL
SELECT season, franchise, yamplayer_id, gsis_id, value
FROM season_av_seasons
)
SELECT b.season, b.franchise, b.yamplayer_id, b.gsis_id, b.value * coalesce(ppw.weight, career.weight, 1.0) AS value
FROM base AS b
LEFT JOIN player_position_weight AS ppw
    ON ppw.season = b.season AND ppw.franchise = b.franchise AND ppw.yamplayer_id = b.yamplayer_id
LEFT JOIN player_position_weight AS career
    ON career.season IS NULL AND career.yamplayer_id = b.yamplayer_id;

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
    UNION ALL
    -- AV measures: PFR's Approximate Value is a career total, so it's one row per pick (offset 0).
    --   av:        AV earned with the drafting team (dr_av)
    --   av_career: weighted career AV with any team (w_av), the "balled out elsewhere" view
    -- Missing AV means no AV earned, so it counts as 0. Trades are left out for AV (see 06).
    -- Draft-day trades (see 01): PFR's "drafting team" is the team that held him for a day, so use
    -- career AV for the team that actually got him (Eli Manning's career was all with the Giants).
    SELECT
          dp.season * 1000 + dp.pick AS pick_id
        , 0 AS season_offset
        , coalesce(CASE WHEN getvariable('measure') = 'av' AND NOT pk.draft_day_trade THEN dp.dr_av ELSE dp.w_av END, 0) AS value
    FROM nflverse.draft_picks AS dp
    JOIN picks AS pk
        ON pk.pick_id = dp.season * 1000 + dp.pick
    WHERE getvariable('measure') IN ('av', 'av_career')
)
GROUP BY pick_id, season_offset;
