-- season_av measure: PFR's Approximate Value for each season with each team, as is.
-- AV already counts playing time (no snaps, little or no AV) and splits a team's credit among
-- positions its own way (the line gets 5/11 of the offense's), so it isn't multiplied by playing
-- time and runs without salary weights (--position-value none): "by PFR's measure", not ours.
-- Whole numbers, about 6,600 per season league-wide. Source: pfr.season_av (processors/pfr_av.py),
-- 2000 on, one row per player per team; PFR's team codes map straight to franchises.
-- Every counted roster season gets a row: PFR lists only players who played, so a season on the
-- roster with no AV row is 0 AV, not a missing season. (Missing, the trade projection would average
-- only his seasons with AV, and a player with AV in one of three seasons would project from that one.)
CREATE OR REPLACE TEMP TABLE season_av_seasons AS
WITH gsis AS (
    SELECT yamplayer_id, any_value(gsis_id) AS gsis_id
    FROM nflverse.players
    WHERE yamplayer_id IS NOT NULL
    GROUP BY yamplayer_id
)
, av AS (
    SELECT sa.season, fm.franchise, sa.yamplayer_id, sum(sa.av) AS av
    FROM pfr.season_av AS sa
    JOIN franchise_map AS fm ON fm.code = sa.pfr_team
    WHERE sa.yamplayer_id IS NOT NULL
        AND sa.season <= getvariable('last_season')
    GROUP BY sa.season, fm.franchise, sa.yamplayer_id
)
, roster AS (
    SELECT DISTINCT season, franchise, yamplayer_id
    FROM counted_roster_seasons
    WHERE yamplayer_id IS NOT NULL
        AND season <= getvariable('last_season')
)
SELECT
      coalesce(av.season, r.season) AS season
    , coalesce(av.franchise, r.franchise) AS franchise
    , coalesce(av.yamplayer_id, r.yamplayer_id) AS yamplayer_id
    , g.gsis_id
    , coalesce(av.av, 0) AS value
FROM av
FULL OUTER JOIN roster AS r
    ON r.season = av.season AND r.franchise = av.franchise AND r.yamplayer_id = av.yamplayer_id
LEFT JOIN gsis AS g ON g.yamplayer_id = coalesce(av.yamplayer_id, r.yamplayer_id)
WHERE getvariable('measure') = 'season_av';
