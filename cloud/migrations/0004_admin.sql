-- The bell and the administrator's panel (src/inbox.js, src/admin.js).

-- each account's messages, kept until read and after (the bell counts the unread): an administrator's request for more
-- (kind 'ask'), his answer ('give', 'limit', 'pause', 'resume'), the month's 80% and limit ('warn', 'limit').
-- ref: what a message is about, so the same one is never kept twice (the month and limit for 'warn'; the account and
-- day for 'ask'); none: every one kept
CREATE TABLE inbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id TEXT NOT NULL,
  at INTEGER NOT NULL,
  kind TEXT NOT NULL,
  text TEXT NOT NULL,
  ref TEXT,
  read INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX inbox_user ON inbox(user_id, read);
CREATE UNIQUE INDEX inbox_once ON inbox(user_id, kind, ref);

-- everything the administrator did from the panel (or Give $5 more): who did it, to which account, and what
CREATE TABLE admin_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at INTEGER NOT NULL,
  admin TEXT NOT NULL,                    -- the administrator's account id
  action TEXT NOT NULL,                   -- give, limit, pause, resume, delete
  target TEXT NOT NULL,                   -- the account's id
  detail TEXT                             -- JSON: the amounts, or what was deleted
);

-- 1: paused by the administrator (no R2 call for it at all: nothing goes up, nothing plays from the cloud)
ALTER TABLE users ADD COLUMN paused INTEGER NOT NULL DEFAULT 0;

-- the account's learnt cue style (the Mac's Learn from my cues: its settings and naming, no song names, paths or
-- sound), so it survives a reinstall and reaches its other Macs and the phone; the newest wins (style_at: when it was
-- made, by the Mac's clock); style_saved: when last saved here (one save a minute)
ALTER TABLE users ADD COLUMN style TEXT;
ALTER TABLE users ADD COLUMN style_at INTEGER;
ALTER TABLE users ADD COLUMN style_saved INTEGER NOT NULL DEFAULT 0;
-- when this account last shared its style to the pool (one share a minute)
ALTER TABLE users ADD COLUMN style_shared INTEGER NOT NULL DEFAULT 0;

-- cue styles shared by choice (Options: off unless switched on), each kept as its own record: one per install and
-- genre group, never merged with another or read by the cue setter; on file for the administrator (export) only.
-- No account in it: install is a random id the Mac makes for itself, so its own record is replaced, and taken out
-- when sharing is switched off
CREATE TABLE style_pool (
  install TEXT NOT NULL,
  genre TEXT NOT NULL,                    -- the genre group of the songs it learnt from
  songs INTEGER NOT NULL,                 -- how many songs it learnt from
  version TEXT NOT NULL,                  -- the app's version
  at INTEGER NOT NULL,                    -- when it was shared
  style TEXT NOT NULL,
  PRIMARY KEY (install, genre)
) WITHOUT ROWID;

-- which account shares from each install (the first to share from it): only that account may replace or take out
-- its records. Kept apart from the pool, so no record carries an account and the export never shows one; it goes,
-- with that install's records, when the account is deleted
CREATE TABLE style_installs (
  install TEXT PRIMARY KEY,
  user_id TEXT NOT NULL
) WITHOUT ROWID;
CREATE INDEX style_installs_user ON style_installs(user_id);

-- the newest phone edit this account's Mac has asked for after (/api/mac/edits since, /api/mac/songs ack): edits
-- after it are ones the Mac hasn't taken yet (the administrator's delete says so and asks for them typed too)
ALTER TABLE users ADD COLUMN mac_seq INTEGER NOT NULL DEFAULT 0;
