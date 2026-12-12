-- skill_epa measure (QB/RB/WR/TE only): EPA above a backup, scaled by position.
--   epa:   passing + rushing + receiving EPA for the season with that team (regular season)
--   plays: pass attempts + sacks taken + carries + targets
--   above_backup = epa - plays x (EPA per play of backups at his position that season)
--   value = above_backup / spread of above_backup among starters at his position that season
-- So 0 = didn't play (or played exactly like a backup), positive = better than a backup on his
-- volume, negative = on the field but worse than a backup. Scaling by position keeps QBs' huge
-- EPA swings from drowning out everyone else. Starters per team: 1 QB, 1 RB, 3 WR, 1 TE by plays.
-- Teammates still matter: a WR's EPA depends on his QB, and a QB's on his line and receivers.
CREATE OR REPLACE TEMP TABLE skill_epa_parts AS
WITH player_team_seasons AS (
    SELECT
          ps.season
        , fm.franchise
        , ps.yamplayer_id
        , ps.player_id AS gsis_id
        , arg_max(position_group(ps.position), coalesce(ps.attempts, 0) + coalesce(ps.carries, 0) + coalesce(ps.targets, 0)) AS grp
        , sum(coalesce(ps.passing_epa, 0) + coalesce(ps.rushing_epa, 0) + coalesce(ps.receiving_epa, 0)) AS epa
        , sum(coalesce(ps.attempts, 0) + coalesce(ps.sacks_suffered, 0) + coalesce(ps.carries, 0) + coalesce(ps.targets, 0)) AS plays
    FROM nflverse.player_stats AS ps
    JOIN franchise_map AS fm
        ON fm.code = ps.team
    WHERE ps.season_type = 'REG'
        AND ps.yamplayer_id IS NOT NULL
    GROUP BY ps.season, fm.franchise, ps.yamplayer_id, ps.player_id
)
, ranked AS (
    SELECT
          pts.*
        , row_number() OVER (PARTITION BY pts.season, pts.franchise, pts.grp ORDER BY pts.plays DESC) <= psc.starters AS is_starter
    FROM player_team_seasons AS pts
    JOIN position_starter_counts AS psc
        ON psc.grp = pts.grp
    WHERE pts.grp IN ('QB', 'RB', 'WR', 'TE')
        AND pts.plays > 0
)
, backup_rate AS (
    SELECT season, grp, sum(epa) / sum(plays) AS epa_per_play
    FROM ranked
    WHERE NOT is_starter
    GROUP BY season, grp
)
, above_backup AS (
    SELECT r.*, r.epa - r.plays * coalesce(br.epa_per_play, 0) AS epa_above_backup
    FROM ranked AS r
    LEFT JOIN backup_rate AS br
        ON br.season = r.season AND br.grp = r.grp
)
SELECT * FROM above_backup;

-- The measure itself: EPA above a backup in units of starters' spread at his position that season.
-- (skill_epa_parts also feeds the QB quality reading of the value measure, see 02a_value_quality.)
CREATE OR REPLACE TEMP TABLE skill_epa_seasons AS
WITH starter_spread AS (
    SELECT season, grp, stddev_samp(epa_above_backup) AS spread
    FROM skill_epa_parts
    WHERE is_starter
    GROUP BY season, grp
)
SELECT
      ab.season
    , ab.franchise
    , ab.yamplayer_id
    , ab.gsis_id
    , ab.epa_above_backup / ss.spread AS value
FROM skill_epa_parts AS ab
JOIN starter_spread AS ss
    ON ss.season = ab.season AND ss.grp = ab.grp;
