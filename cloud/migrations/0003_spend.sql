-- The R2 budget (src/spend.js): operations counted before each R2 call, so the cloud stays inside R2's free amounts
-- and each account inside its month's limit.

-- one row a month for every account together (who '*', period 'YYYY-MM'), and for each account one a month
-- (who = user id, period 'YYYY-MM') and one a day (period 'YYYY-MM-DD'), UTC. tag: the request that last counted
-- here (ties the rows' updates). peak: the most bytes kept this month (the account's, or every account's for '*')
CREATE TABLE spend (
  period TEXT NOT NULL,
  who TEXT NOT NULL,
  a INTEGER NOT NULL DEFAULT 0,           -- Class A: writes and listings
  b INTEGER NOT NULL DEFAULT 0,           -- Class B: reads
  tag TEXT,
  peak INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (period, who)
) WITHOUT ROWID;

-- u/<id>/lists.json counted in bytes_used too (its size now, so a new copy counts only the difference)
ALTER TABLE users ADD COLUMN lists_bytes INTEGER NOT NULL DEFAULT 0;

-- the account's own month limit in dollars (./deploy.sh extend), or none: PER_USER_USD
ALTER TABLE users ADD COLUMN cap_usd REAL;

-- the cloud stopped as a whole (one row, or none: open). mode: 'readonly' (no Class A: nothing new goes up, what's
-- there still plays), 'resting' (no R2 call at all) or 'stopped' (resting, by hand: ./deploy.sh stop, and only
-- ./deploy.sh start lifts it). Set every 5 minutes by the cron's watch (src/spend.js), apart from the counting itself.
CREATE TABLE halt (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  mode TEXT NOT NULL CHECK (mode IN ('readonly', 'resting', 'stopped')),
  why TEXT NOT NULL,
  at INTEGER NOT NULL
);

-- files of a deleted account still in R2: counted in the cloud's total (as bytes_used was) until R2 has let them go
CREATE TABLE orphans (
  key TEXT PRIMARY KEY,
  size INTEGER NOT NULL
) WITHOUT ROWID;
