-- The Crate cloud: every row belongs to one user (user_id) and every query names it.

CREATE TABLE users (
  id TEXT PRIMARY KEY,                    -- 32 hex, random
  email TEXT UNIQUE,                      -- lower case; only a provider-verified address
  plan TEXT NOT NULL DEFAULT 'free',
  bytes_used INTEGER NOT NULL DEFAULT 0,  -- sum of this user's blobs
  liked TEXT,                             -- the name the Mac gives Liked Songs
  created INTEGER NOT NULL
);

-- how a user signs in: ('google', sub), ('apple', sub), ('email', address)
CREATE TABLE identities (
  provider TEXT NOT NULL,
  subject TEXT NOT NULL,
  user_id TEXT NOT NULL REFERENCES users(id),
  created INTEGER NOT NULL,
  PRIMARY KEY (provider, subject)
);
CREATE INDEX identities_user ON identities(user_id);

-- signed-in phones and browsers (kind 'web', a cookie) and Macs (kind 'mac', a bearer token); only the SHA-256 is kept
CREATE TABLE sessions (
  hash TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(id),
  kind TEXT NOT NULL,
  label TEXT,
  created INTEGER NOT NULL,
  expires INTEGER NOT NULL,
  seen INTEGER
);
CREATE INDEX sessions_user ON sessions(user_id);

-- one-time email sign-in links (hash only), 15 minutes
CREATE TABLE email_tokens (
  hash TEXT PRIMARY KEY,
  email TEXT NOT NULL,
  next TEXT,
  ip TEXT,
  created INTEGER NOT NULL,
  expires INTEGER NOT NULL,
  used INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX email_tokens_email ON email_tokens(email, created);
CREATE INDEX email_tokens_ip ON email_tokens(ip, created);

-- a Mac being connected: it shows user_code, the signed-in owner allows it on /link, the Mac collects a token
CREATE TABLE device_codes (
  hash TEXT PRIMARY KEY,                  -- SHA-256 of the device code the Mac holds
  user_code TEXT NOT NULL UNIQUE,
  label TEXT,
  user_id TEXT,                           -- set when allowed
  created INTEGER NOT NULL,
  expires INTEGER NOT NULL,
  polled INTEGER,
  ip TEXT                                 -- hashed, for the per-address limit
);
CREATE INDEX device_codes_ip ON device_codes(ip, created);

-- one row per song in a user's library, as the Mac sent it; cues = what the phone sees (the Mac's + phone edits)
CREATE TABLE songs (
  user_id TEXT NOT NULL REFERENCES users(id),
  f TEXT NOT NULL,                        -- the song's path in the music folder, as on the Mac
  hash TEXT,                              -- the Mac's own hash of what it sent: unchanged songs aren't sent again
  meta TEXT NOT NULL,                     -- the song list's row {t, a, bpm, k, g, pl, lists, liked, smart}
  mac TEXT NOT NULL DEFAULT '{}',         -- cues as the Mac last sent them
  cues TEXT NOT NULL DEFAULT '{}',        -- the Mac's with phone edits the Mac hasn't taken yet
  times TEXT NOT NULL DEFAULT '{}',       -- {key: when that slot last changed}
  shift REAL NOT NULL DEFAULT 0,
  grid TEXT,
  smart TEXT,                             -- [[seconds, [names]]] smart cue points, to mark their pads
  aac TEXT, wave TEXT, cover TEXT,        -- blob sha256s
  ok INTEGER NOT NULL DEFAULT 0,          -- "looks good" pressed (time)
  updated INTEGER NOT NULL,
  PRIMARY KEY (user_id, f)
);

-- every phone edit, undo and swap, in order: the Mac takes them by seq; before/after/conflicts are the history
CREATE TABLE edits (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id TEXT NOT NULL REFERENCES users(id),
  id TEXT NOT NULL,
  f TEXT NOT NULL,
  source TEXT NOT NULL,                   -- phone, undo, swap
  t REAL NOT NULL,                        -- when it arrived
  edit_t REAL NOT NULL,                   -- when it was made
  raw TEXT,                               -- {base: {pads, mem}, pads, mem} as the phone sent it (fields the Mac reads); null: changed nothing
  before TEXT, after TEXT,                -- the slots as they were and became (only when it changed something)
  conflicts TEXT NOT NULL DEFAULT '[]',
  UNIQUE (user_id, id)
);
CREATE INDEX edits_user_f ON edits(user_id, f, seq);

-- audio (small AAC), waveforms and covers in R2 at u/<user_id>/<sha256>
CREATE TABLE blobs (
  user_id TEXT NOT NULL REFERENCES users(id),
  sha TEXT NOT NULL,
  kind TEXT NOT NULL,
  size INTEGER NOT NULL,
  created INTEGER NOT NULL,
  PRIMARY KEY (user_id, sha)
);

-- local development only: sign-in mails land here instead of being sent
CREATE TABLE outbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL,
  link TEXT NOT NULL,
  created INTEGER NOT NULL
);
