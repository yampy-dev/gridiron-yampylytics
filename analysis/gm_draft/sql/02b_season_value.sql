-- The measure everything downstream uses: value a player gave a franchise in a season.
--   roster  (02): 1 per season on the roster
--   starter (02): share of the season as a starter
--   depth   (02a): depth level x how much that level plays at his position
--   plays   (02a): actual snaps vs a typical starter at his position (2013+), depth before that
CREATE OR REPLACE TEMP TABLE player_season_value AS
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
WHERE getvariable('measure') = 'plays';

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
