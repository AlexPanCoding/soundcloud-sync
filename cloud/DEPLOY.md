# Putting The Crate cloud live

The cloud is one Cloudflare Worker with a D1 database and an R2 file store, on **Michael's own personal Cloudflare
account**: never Almari's. The iPhone talks only to it; each Mac sends its songs' cues, waveforms and playlists up and
takes the phone's edits back, and the songs themselves go up too, so the phone plays them with the Mac off. It can
never cost more than the table under **Spending** says ($9.99 a month), even with every account hijacked.

## Michael's steps (once, about 10 minutes)

1. Make a free Cloudflare account with a **personal** address (not @almari.store): https://dash.cloudflare.com/sign-up
2. In that account's dashboard: **R2 Object Storage > Purchase R2 Plan** and finish the checkout. It asks for a card;
   it charges nothing while the cloud stays inside R2's free amounts (below). Keep **Workers on the Free plan**: it
   refuses requests past its daily limits and never bills; `deploy.sh` refuses to run on Workers Paid.
3. Open **Workers & Pages** once, so the account gets its own `*.workers.dev` address.
4. In Terminal, sign this Mac's Crate tools in to that account (a browser page opens; pick the personal account):

   ```
   cd ~/soundcloud-sync/cloud && XDG_CONFIG_HOME=~/.config/crate-wrangler npx wrangler login
   ```

That's all that needs him. The rest is one command, run by Claude:

```
./deploy.sh                    # makes the database, the file store, the tables, the keys; prints the address
./deploy.sh invite "Michael"   # a one-time link: open it on the iPhone, tap Join
```

`deploy.sh` uses its own sign-in folder (`~/.config/crate-wrangler`), so it never sees the Almari login on this Mac, and
it stops if the signed-in address ends in @almari.store or an account's name says Almari. Running it again updates
the site; it never remakes the keys (that would sign everyone out).

## Friends

- `./deploy.sh invite "Sam"` prints a link (one use, 14 days). Sam opens it **on the iPhone** and taps Join, and lands
  on **Your crate** (then Share > Add to Home Screen).
- Their Mac: The Crate > Options > Connect, paste the cloud's address; the Mac shows a code to type on Your crate.
- Another device later: **Show a code for my phone** on a signed-in one, typed at `/signin` (10 minutes, once).
- Every account sees only its own songs. `./deploy.sh users` lists them; `./deploy.sh block <invite name or email>` ends
  its sessions and stops it signing in (`unblock` undoes it).
- Invite-only is on (`INVITE_ONLY = "1"` in `wrangler.toml`). Addresses in `invites.txt` (one a line, not committed)
  may also make an account with Google, Apple or emailed links once those are set up. Until then, invites and codes are
  the way in; no mail service is needed.

## Spending: the most it can ever cost (Cloudflare's own pages, read Dec 17, 2026)

Settings in `wrangler.toml`: `ACCOUNT_USD = "10"` (the whole Cloudflare account's ceiling; the code takes no more than
10), `PER_USER_USD = "5"` (each account's month), `MAX_GB = "200"` (each account's space), `MAX_SONGS = "20000"`.
Space for everyone together follows from `ACCOUNT_USD`: 532 GB, the most whose month stays under $10 (`TOTAL_GB` may
set less; `"0"` keeps songs on each Mac and iCloud and stores only cues, waveforms and playlists).

| Line on the bill | The worst month | Why it can't go higher |
|---|---|---|
| R2 storage | ≤ $9.99 | bytes counted in D1 before R2 sees them, uploads in progress included; 532 GB held the whole of a 31-day month = 549.7 GB-month, rounded up to 550, − 10 free = 540 × $0.0185 (the price for new R2 plans from Jan 1, 2027; $0.015 before) |
| R2 writes (Class A) | $0 | ≤ 800,000 a month for everyone (1M free); every R2 call counted in D1 first and refused past it |
| R2 reads (Class B) | $0 | ≤ 8M a month (10M free); the same |
| R2 deletes, downloads | $0 | free on R2 |
| Workers | $0 | Workers Free: past 100,000 requests a day it refuses (error 1027), never bills |
| D1 | $0 | on Workers Free it refuses past its daily limits, never bills |
| **The worst month** | **≤ $9.99** | with every account hijacked and filling every byte on the 1st |

**Each account's month ($5).** The Worker keeps a meter for every account in D1: its space (the month's peak, at
$0.0185 a GB-month) plus its own writes and reads at list price ($4.50 and $0.36 a million), with no free amount taken
off, so the meter reads high, never low. Its page (Your crate), the phone and the Mac show "$X of $5 this month"; at
80% "You've used $4 of your $5 this month."; at $5 the account uploads and plays nothing more until the 1st (other
accounts carry on) and every screen says:

> You've reached this month's limit. The app's administrator is covering your costs for now. To extend it, email <address>.

with one button, **Email**, that opens a message to that address. The address comes from `admin.txt` (one line, kept
out of git because this repo is public); without it the message says "ask the app's administrator" and has no button.
`./deploy.sh extend <email or invite name> <usd>` raises one account's month (up to $10; `default` puts it back); it
works at once. Five accounts at $5 each would pass $10, so the per-account limit is fairness: the account-wide caps
below are what hold the bill.

What holds the whole account under $10, even with every account hijacked overnight:

- **Counted before every R2 call** (`src/spend.js`): the month's writes and reads for everyone, each account's day
  (25,000 writes, 250,000 reads) and its month in dollars, and the space for everyone, in one D1 step; past any of them
  R2 isn't called.
- **The watch** (a Cron Trigger, every 5 minutes, separate from any request): it works out the month's bill so far
  (space at its peak, plus writes and reads past the free amounts); past 90% of `ACCOUNT_USD`, of the month's writes or
  of the space, uploads pause for everyone ("takes nothing new until <the 1st>: what's already there still plays");
  past 90% of the reads it rests ("The Crate's cloud is resting until <the 1st>"). It opens again by itself on the 1st.
- **By hand**: `./deploy.sh stop` makes the whole cloud rest (no R2 call at all) until `./deploy.sh start`.
- **Only the Worker reaches R2**: `deploy.sh` checks, and refuses to go on otherwise, that the bucket's public r2.dev
  address is off, no custom domain is on it, no other Worker is bound to it, it stores in Standard (Infrequent Access
  has no free amount), and no API token has R2 rights. Wrangler's sign-in can't list API tokens: it says so loudly
  unless `CRATE_CF_READ_TOKEN` (a read-only token with API Tokens Read and Billing Read) is set. By hand: dashboard >
  **R2 > Manage API tokens** lists none.
- **A $1 budget alert** is set on the account (Billing > Billable Usage > budget alert): an email the moment anything
  at all is billed.
- `./deploy.sh status` shows the Workers plan, the R2 checks, the cloud's state (open, taking nothing new, resting,
  stopped), this month's writes, reads and space against the budget, the bill so far against `ACCOUNT_USD`, and each
  account's month against its limit, with a PROBLEM line naming any account past 80%. (A daily email of that isn't
  free: Cloudflare's Email Routing needs a domain on the account. The $1 budget alert is the email.)

Other limits: a rate limit binding allows 60 sync calls a minute an account. A first upload of a large library writes
many D1 rows: past 100,000 rows in a day it carries on the next day by itself. If the Mac's log shows error 1102 (CPU
time, the 10 ms limit), that's a bug to fix here: never move to Workers Paid, which bills.

Cloudflare's spending limits cover Workers and Durable Objects, not R2, and budget alerts only email; so the caps above
live in the code. Sources: R2 pricing https://developers.cloudflare.com/r2/pricing/ (a GB-month is the daily peak
averaged over 30 days; usage rounded up) · R2 needs a subscription bought at checkout
https://developers.cloudflare.com/r2/get-started/ · Workers limits https://developers.cloudflare.com/workers/platform/limits/
and pricing https://developers.cloudflare.com/workers/platform/pricing/ · D1 https://developers.cloudflare.com/d1/platform/pricing/
· rate limit binding https://developers.cloudflare.com/workers/runtime-apis/bindings/rate-limit/ · Cron Triggers
https://developers.cloudflare.com/workers/configuration/cron-triggers/ · budget alerts
https://developers.cloudflare.com/billing/manage/budget-alerts/ · spending limits
https://developers.cloudflare.com/billing/manage/spend-management/ · Email Routing needs a domain
https://developers.cloudflare.com/email-routing/get-started/
