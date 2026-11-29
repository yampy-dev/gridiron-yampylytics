-- madden measure: EA Madden launch rating above replacement, per roster season.
--   madden_ratings (run.py, from the madden.player_seasons table; built by process-madden): every roster
--   player-season with z = standard deviations from the average at his position in that edition,
--   and fill_type = rated / hole / edge / never_rated (see analysis/madden/madden_values.py).
--   replacement = the 10th percentile of rated players at the position: a bottom-of-roster player.
--   value = z above replacement, floored at 0, for each season he counts on a roster (02).
-- madden_fill = false counts only real ratings: filled seasons get replacement level (0), the
-- conservative check on the filling.
CREATE OR REPLACE TEMP TABLE madden_seasons AS
WITH replacement AS (
    SELECT grp, quantile_cont(z, 0.10) AS z_replacement
    FROM madden_ratings
    WHERE fill_type = 'rated'
    GROUP BY grp
)
SELECT
      crs.season
    , crs.franchise
    , crs.yamplayer_id
    , crs.gsis_id
    , greatest(
          0
        , CASE WHEN getvariable('madden_fill') OR m.fill_type = 'rated' THEN m.z ELSE r.z_replacement END
          - r.z_replacement
      ) AS value
FROM counted_roster_seasons AS crs
JOIN madden_ratings AS m
    ON m.season = crs.season
    AND m.yamplayer_id = crs.yamplayer_id
JOIN replacement AS r
    ON r.grp = m.grp
WHERE getvariable('measure') = 'madden';
