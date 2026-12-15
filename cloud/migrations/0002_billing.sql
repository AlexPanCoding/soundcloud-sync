-- Billing (Stripe): the user's Stripe customer, and each Stripe event handled once.

ALTER TABLE users ADD COLUMN stripe_customer TEXT;
CREATE UNIQUE INDEX users_stripe ON users(stripe_customer);

CREATE TABLE stripe_events (
  id TEXT PRIMARY KEY,                    -- Stripe's event id
  type TEXT NOT NULL,
  user_id TEXT,                           -- the user it was about, when known
  created INTEGER NOT NULL,
  alert INTEGER NOT NULL DEFAULT 0        -- 1: a dispute, refund or fraud warning for the owner to look at
);
