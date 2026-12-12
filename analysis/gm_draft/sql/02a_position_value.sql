-- Positional value: what the league pays a starting-caliber player at each position, from
-- OverTheCap contracts. Multiplies every season's value, so a season of starting QB counts for
-- more than a season of starting long snapper. position_value setting:
--   none         every position counts the same (weight 1), the original measures
--   market       weight = position's market price / the average starter's price
--   market_sqrt  square root of that, a softer version so QBs don't swamp everything else
-- Market price for a position = average cap % (APY / cap) of the top 32 x starters veteran
-- contracts active that season (32 QBs, 160 OL...), averaged over the market seasons. Rookie deals
-- (signed in the draft year) are left out: they're set by slot, not by the market.
-- One fixed set of weights: OTC's history is only complete from 2017 on (before that it's mostly
-- the biggest deals), so earlier seasons use the same weights.
-- Weights are scaled so the average starter slot (25 per team, including K/P/LS) is 1.
CREATE OR REPLACE TEMP TABLE position_market AS
WITH veteran_contracts AS (
    SELECT
          CASE
              WHEN position IN ('ED', 'IDL') AND getvariable('front_seven') = 'split' THEN CASE position WHEN 'IDL' THEN 'DI' ELSE 'ED' END
              WHEN position IN ('ED', 'IDL') THEN 'DL'
              ELSE position_group(position)
          END AS grp
        , year_signed
        , years
        , apy_cap_pct
    FROM nflverse.contracts
    WHERE year_signed > coalesce(draft_year, 0)
        AND years > 0
        AND apy_cap_pct > 0
)
, active AS (
    SELECT s.season, vc.grp, vc.apy_cap_pct
    FROM veteran_contracts AS vc
    JOIN range(getvariable('market_first_season'), getvariable('market_last_season') + 1) AS s(season)
        ON s.season >= vc.year_signed
        AND s.season < vc.year_signed + vc.years
)
, ranked AS (
    SELECT a.season, a.grp, a.apy_cap_pct, psc.starters
        , row_number() OVER (PARTITION BY a.season, a.grp ORDER BY a.apy_cap_pct DESC) AS market_rank
    FROM active AS a
    JOIN position_starter_counts AS psc
        ON psc.grp = a.grp
)
, season_prices AS (
    SELECT season, grp, any_value(starters) AS starters, avg(apy_cap_pct) AS price
    FROM ranked
    WHERE market_rank <= 32 * starters
    GROUP BY season, grp
)
, prices AS (
    SELECT grp, any_value(starters) AS starters, avg(price) AS price
    FROM season_prices
    GROUP BY grp
)
SELECT
      grp
    , round(100 * price, 2) AS cap_pct
    , price / (sum(price * starters) OVER () / sum(starters) OVER ()) AS market_weight
    , sqrt(price) / (sum(sqrt(price) * starters) OVER () / sum(starters) OVER ()) AS market_sqrt_weight
FROM prices;

-- Each player's position group per team-season: the group he was listed at most weeks
-- (season rosters before weekly rosters exist), falling back to his most common group overall.
CREATE OR REPLACE TEMP TABLE player_position_weight AS
WITH listed AS (
    SELECT season, franchise, yamplayer_id, grp, count(*) AS weeks
    FROM roster_weeks
    WHERE grp IS NOT NULL
    GROUP BY season, franchise, yamplayer_id, grp
    UNION ALL
    SELECT r.season, fm.franchise, r.yamplayer_id, player_group(r.position, r.season, r.yamplayer_id), 1
    FROM nflverse.rosters AS r
    JOIN franchise_map AS fm
        ON fm.code = r.team
    WHERE r.season < (SELECT min(season) FROM nflverse.rosters_weekly)
        AND r.yamplayer_id IS NOT NULL
        AND position_group(r.position) IS NOT NULL
)
, team_season AS (
    SELECT season, franchise, yamplayer_id, arg_max(grp, weeks) AS grp
    FROM listed
    GROUP BY season, franchise, yamplayer_id
)
, career AS (
    SELECT yamplayer_id, arg_max(grp, weeks) AS grp
    FROM (SELECT yamplayer_id, grp, sum(weeks) AS weeks FROM listed GROUP BY yamplayer_id, grp)
    GROUP BY yamplayer_id
)
SELECT
      ts.season
    , ts.franchise
    , ts.yamplayer_id
    , ts.grp
    , CASE getvariable('position_value')
        WHEN 'market' THEN pm.market_weight
        WHEN 'market_sqrt' THEN pm.market_sqrt_weight
        ELSE 1.0
      END AS weight
FROM team_season AS ts
JOIN position_market AS pm
    ON pm.grp = ts.grp
UNION ALL
SELECT NULL, NULL, c.yamplayer_id, c.grp
    , CASE getvariable('position_value')
        WHEN 'market' THEN pm.market_weight
        WHEN 'market_sqrt' THEN pm.market_sqrt_weight
        ELSE 1.0
      END
FROM career AS c
JOIN position_market AS pm
    ON pm.grp = c.grp;
