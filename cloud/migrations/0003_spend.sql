-- The R2 budget (src/spend.js): operations counted before each R2 call, so the cloud stays inside R2's free amounts
-- and each account inside its month's limit.

-- one row a month (period 'YYYY-MM', UTC) for each account (who = user id; 'audit': the cron's own listings), with
-- its day in the same row (day, da, db: today's counts, started again on a new day), so each R2 call writes one row
-- (D1 Free: 100,000 rows written a day). who '*': only the month's peak of every account's bytes together.
-- peak: the most bytes kept this month (the account's, or every account's for '*')
CREATE TABLE spend (
  period TEXT NOT NULL,
  who TEXT NOT NULL,
  a INTEGER NOT NULL DEFAULT 0,           -- Class A this month: writes and listings
  b INTEGER NOT NULL DEFAULT 0,           -- Class B this month: reads
  day TEXT,                               -- 'YYYY-MM-DD': the day da and db count
  da INTEGER NOT NULL DEFAULT 0,
  db INTEGER NOT NULL DEFAULT 0,
  peak INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (period, who)
) WITHOUT ROWID;

-- a file on its way to R2: the put's own token (0: there). gc and an account's delete never count it gone while it is
-- on its way, and the upload checks its row is still there after the put (else it takes the file out again)
ALTER TABLE blobs ADD COLUMN pending INTEGER NOT NULL DEFAULT 0;

-- u/<id>/lists.json counted in bytes_used too (its size now, so a new copy counts only the difference)
ALTER TABLE users ADD COLUMN lists_bytes INTEGER NOT NULL DEFAULT 0;
-- (a copy made before this was counted nowhere: its hash forgotten, so each Mac sends it again on its next run and the
-- copy is counted then, at its size)
UPDATE users SET lists_hash = NULL WHERE lists_hash IS NOT NULL;

-- the administrator's own invite (./deploy.sh invite --admin) carries admin.txt's address: the account it makes is the
-- administrator's (ADMIN_EMAIL), with no Google, Apple or email sign-in needed. Only deploy.sh writes it.
ALTER TABLE invites ADD COLUMN email TEXT;
-- until when a copy of it is on its way (one at a time: the size counted is the copy kept)
ALTER TABLE users ADD COLUMN lists_busy INTEGER NOT NULL DEFAULT 0;

-- the account's own month limit in dollars (./deploy.sh extend), or none: PER_USER_USD
ALTER TABLE users ADD COLUMN cap_usd REAL;

-- the cloud stopped as a whole (one row, or none: open). mode: 'readonly' (no Class A: nothing new goes up, what's
-- there still plays), 'resting' (no R2 call at all) or 'stopped' (resting, by hand: ./deploy.sh stop, and only
-- ./deploy.sh start lifts it). Set every 5 minutes by the cron's watch (src/spend.js), apart from the counting itself.
-- why 'mismatch' (readonly): R2 holds files D1 doesn't count; it stays until ./deploy.sh start, like 'stopped'.
CREATE TABLE halt (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  mode TEXT NOT NULL CHECK (mode IN ('readonly', 'resting', 'stopped')),
  why TEXT NOT NULL,
  at INTEGER NOT NULL
);

-- files of a deleted account still in R2: counted in the cloud's total (as bytes_used was) until R2 has let them go
-- until: a file that was on its way when its account went (it may still land): kept counted, and deleted again on
-- every watch, until then
CREATE TABLE orphans (
  key TEXT PRIMARY KEY,
  size INTEGER NOT NULL,
  until INTEGER
) WITHOUT ROWID;

-- the watch's walk through the bucket, a few pages a run (cursor: where the next starts; null: from the top), and the
-- bytes it found there this walk that D1 doesn't count
CREATE TABLE audit (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  cursor TEXT,
  found INTEGER NOT NULL DEFAULT 0,
  started INTEGER NOT NULL
);

-- an account's "Ask for more" (spend.js ask): one a day; ./deploy.sh status lists the open ones, extend closes them
CREATE TABLE asks (
  user_id TEXT NOT NULL,
  day TEXT NOT NULL,
  at INTEGER NOT NULL,
  who TEXT NOT NULL,                      -- its email, else its id
  usd REAL NOT NULL,                      -- this month so far
  cap REAL NOT NULL,                      -- its limit then
  bytes INTEGER NOT NULL,
  songs INTEGER NOT NULL,
  limited INTEGER NOT NULL,               -- 1: at its limit
  closed INTEGER,                         -- when ./deploy.sh extend answered it
  PRIMARY KEY (user_id, day)
) WITHOUT ROWID;
