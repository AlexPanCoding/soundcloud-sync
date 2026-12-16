-- Invite-only accounts, signing in a second device with a code, a blocked switch, the decks' playlists.

ALTER TABLE users ADD COLUMN blocked INTEGER NOT NULL DEFAULT 0;  -- 1: no sign-in, no sessions (deploy.sh block)
ALTER TABLE users ADD COLUMN lists_hash TEXT;                     -- the Mac's hash of u/<id>/lists.json

-- one-time invite links (deploy.sh invite): only the SHA-256 of the code; used once, then it names the account
CREATE TABLE invites (
  hash TEXT PRIMARY KEY,
  label TEXT,
  created INTEGER NOT NULL,
  expires INTEGER NOT NULL,
  user_id TEXT
);

-- a signed-in browser shows a code; another device types it on /signin (10 minutes, once)
CREATE TABLE signin_codes (
  hash TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(id),
  created INTEGER NOT NULL,
  expires INTEGER NOT NULL
);
CREATE INDEX signin_codes_user ON signin_codes(user_id);

-- wrong codes, counted per address or account for an hour
CREATE TABLE throttle (
  key TEXT NOT NULL,
  created INTEGER NOT NULL
);
CREATE INDEX throttle_key ON throttle(key, created);
