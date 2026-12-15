// Plans and payment through Stripe: Checkout to start a plan, the Customer Portal to change or cancel it, and
// Stripe's signed webhooks to set the plan. Stripe is the record: every event re-reads the customer's subscriptions.
// Only test keys work unless STRIPE_LIVE is "1" (that switch, and the live keys, are the owner's step).
import {json, fail, now, esc, equal} from './util.js';
import {plans, plan, FEATURES} from './plans.js';
import {page} from './auth.js';

const API = 'https://api.stripe.com/v1/';
const VERSION = '2026-11-18.endive';
const TOLERANCE = 300;  // seconds a webhook's signature stays good
const PAID = new Set(['active', 'trialing', 'past_due']);  // past_due: Stripe is still retrying the card
const SYNC = new Set(['checkout.session.completed', 'checkout.session.async_payment_succeeded',
  'checkout.session.async_payment_failed', 'customer.subscription.created', 'customer.subscription.updated',
  'customer.subscription.deleted', 'customer.subscription.paused', 'customer.subscription.resumed',
  'invoice.paid', 'invoice.payment_failed']);
const ALERT = new Set(['charge.dispute.created', 'charge.refunded', 'radar.early_fraud_warning.created']);

/** The API key, only a test one unless live is switched on. */
export function key(env) {
  const k = env.STRIPE_KEY || '';
  if (/^(sk|rk)_test_\w+$/.test(k)) return k;
  if (/^(sk|rk)_live_\w+$/.test(k) && env.STRIPE_LIVE === '1') return k;
  return null;
}
export const test = env => /^(sk|rk)_test_/.test(key(env) || '');

/** {plan: Stripe price id}, only plans that exist. */
export function prices(env) {
  let p = {};
  try { p = JSON.parse(env.STRIPE_PRICES || '{}'); } catch { /* none */ }
  const known = plans(env);
  return Object.fromEntries(Object.entries(p).filter(([k, v]) => k !== 'free' && known[k] && /^price_\w+$/.test(v)));
}
export const on = env => !!key(env) && (env.STRIPE_WEBHOOK_SECRET || '').length >= 16 && Object.keys(prices(env)).length > 0;

function form(v, pre = '', out = new URLSearchParams()) {
  if (Array.isArray(v)) v.forEach((x, i) => form(x, `${pre}[${i}]`, out));
  else if (v && typeof v === 'object') for (const [k, x] of Object.entries(v)) form(x, pre ? `${pre}[${k}]` : k, out);
  else if (v !== undefined && v !== null) out.append(pre, String(v));
  return out;
}

async function stripe(env, method, path, params, idem) {
  const k = key(env);
  if (!k) throw new Error('billing is not set up');
  const q = method === 'GET' && params ? '?' + form(params) : '';
  const headers = {Authorization: `Bearer ${k}`, 'Stripe-Version': VERSION};
  if (method !== 'GET') headers['Content-Type'] = 'application/x-www-form-urlencoded';
  if (idem) headers['Idempotency-Key'] = idem;
  const r = await fetch(API + path + q, {method, headers, body: method === 'GET' ? undefined : form(params || {}).toString()});
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(`Stripe ${method} ${path}: ${r.status} ${d.error && d.error.message || ''}`);
  return d;
}

async function customerOf(env, user) {
  const row = await env.DB.prepare('SELECT stripe_customer FROM users WHERE id = ?').bind(user.id).first();
  return row && row.stripe_customer || null;
}

/** The user's Stripe customer, made once (two clicks at once still make one: Stripe's idempotency key). */
async function customer(env, user) {
  const had = await customerOf(env, user);
  if (had) return had;
  const c = await stripe(env, 'POST', 'customers', {email: user.email || undefined, metadata: {crate_user: user.id}},
    `crate-customer-${user.id}`);
  await env.DB.prepare('UPDATE users SET stripe_customer = ? WHERE id = ? AND stripe_customer IS NULL').bind(c.id, user.id).run();
  return customerOf(env, user);
}

const go = url => new Response(null, {status: 303, headers: {Location: url, 'Cache-Control': 'no-store'}});
const stripeUrl = (u, host) => typeof u === 'string' && u.startsWith(`https://${host}/`);

/** POST /billing/checkout (plan=pro): Stripe Checkout for that plan; already paying: the portal. */
export async function checkout(req, env, user) {
  if (!on(env)) return fail(404, 'not found');
  const name = new URLSearchParams(await req.text()).get('plan') || '', price = prices(env)[name];
  if (!price) return fail(400, 'No such plan.');
  if (plan(env, user.plan) !== plan(env, 'free')) return portal(req, env, user);
  const origin = new URL(req.url).origin;
  const s = await stripe(env, 'POST', 'checkout/sessions', {
    mode: 'subscription', customer: await customer(env, user), client_reference_id: user.id,
    line_items: [{price, quantity: 1}], success_url: `${origin}/account?paid=1`, cancel_url: `${origin}/account`,
    integration_identifier: 'crate-plans-qmzvtrkw',
  });
  return stripeUrl(s.url, 'checkout.stripe.com') ? go(s.url) : fail(502, 'Payment page unavailable. Try again.');
}

/** POST /billing/portal: Stripe's own page to change the card, switch or cancel the plan, see invoices. */
export async function portal(req, env, user) {
  if (!on(env)) return fail(404, 'not found');
  const c = await customerOf(env, user);
  if (!c) return go('/account');
  const s = await stripe(env, 'POST', 'billing_portal/sessions', {customer: c, return_url: `${new URL(req.url).origin}/account`});
  return stripeUrl(s.url, 'billing.stripe.com') ? go(s.url) : fail(502, 'Billing page unavailable. Try again.');
}

const hexOf = async (secret, text) => {
  const k = await crypto.subtle.importKey('raw', new TextEncoder().encode(secret), {name: 'HMAC', hash: 'SHA-256'}, false, ['sign']);
  return [...new Uint8Array(await crypto.subtle.sign('HMAC', k, new TextEncoder().encode(text)))]
    .map(b => b.toString(16).padStart(2, '0')).join('');
};

/** Stripe-Signature: t=<time>,v1=<hex>[,v1=...]: HMAC-SHA256 of "<t>.<body>" with the endpoint's signing secret. */
export async function signed(env, header, text) {
  const parts = (header || '').split(',').map(p => p.split('=')), t = Number((parts.find(p => p[0] === 't') || [])[1]);
  if (!Number.isInteger(t) || Math.abs(now() - t) > TOLERANCE) return false;
  const want = await hexOf(env.STRIPE_WEBHOOK_SECRET, `${t}.${text}`);
  return parts.some(p => p[0] === 'v1' && equal(p[1], want));
}

/** The best plan among a customer's subscriptions (most storage wins), else free. */
async function settle(env, cust) {
  const u = await env.DB.prepare('SELECT id FROM users WHERE stripe_customer = ?').bind(cust).first();
  if (!u) return null;
  const byPrice = Object.fromEntries(Object.entries(prices(env)).map(([k, v]) => [v, k]));
  const subs = await stripe(env, 'GET', 'subscriptions', {customer: cust, status: 'all', limit: 100});
  let best = 'free';
  for (const s of subs.data || []) {
    if (!PAID.has(s.status)) continue;
    for (const it of (s.items && s.items.data) || []) {
      const p = byPrice[it.price && it.price.id];
      if (p && plan(env, p).bytes > plan(env, best).bytes) best = p;
    }
  }
  await env.DB.prepare('UPDATE users SET plan = ? WHERE id = ?').bind(best, u.id).run();
  return u.id;
}

/** POST /stripe/webhook: checked, handled once, answered 200 only when done (Stripe retries otherwise). */
export async function webhook(req, env) {
  if (!on(env)) return fail(404, 'not found');
  const text = await req.text();
  if (text.length > 1 << 20 || !(await signed(env, req.headers.get('Stripe-Signature'), text))) return fail(400, 'bad signature');
  let ev;
  try { ev = JSON.parse(text); } catch { return fail(400, 'bad request'); }
  if (!ev || typeof ev.id !== 'string' || typeof ev.type !== 'string') return fail(400, 'bad request');
  if (await env.DB.prepare('SELECT 1 FROM stripe_events WHERE id = ?').bind(ev.id).first()) return json({ok: true, had: true});
  const o = (ev.data && ev.data.object) || {};
  let cust = typeof o.customer === 'string' ? o.customer : o.customer && o.customer.id, user = null;
  const alert = ALERT.has(ev.type);
  if (alert && !cust && typeof o.charge === 'string') cust = (await stripe(env, 'GET', `charges/${o.charge}`)).customer;
  if (SYNC.has(ev.type) && cust) user = await settle(env, cust);
  else if (cust) user = (await env.DB.prepare('SELECT id FROM users WHERE stripe_customer = ?').bind(cust).first() || {}).id || null;
  if (alert) console.error('PROBLEM billing:', ev.type, ev.id, 'customer', cust);  // the owner looks in Stripe
  await env.DB.prepare('INSERT OR IGNORE INTO stripe_events (id, type, user_id, created, alert) VALUES (?, ?, ?, ?, ?)')
    .bind(ev.id, ev.type, user, now(), alert ? 1 : 0).run();
  return json({ok: true});
}

/** Before an account is deleted: its subscriptions end now, so nobody pays for a deleted account. */
export async function cancelAll(env, user) {
  const c = await customerOf(env, user);
  if (!c || !key(env)) return;
  const subs = await stripe(env, 'GET', 'subscriptions', {customer: c, status: 'all', limit: 100});
  for (const s of subs.data || []) if (!['canceled', 'incomplete_expired'].includes(s.status)) await stripe(env, 'DELETE', `subscriptions/${s.id}`);
}

// ---- pages ---------------------------------------------------------------------------------------------------------

const gb = n => n >= 1024 ** 3 ? `${Math.round(n / 1024 ** 3)} GB` : `${Math.round(n / 1024 ** 2)} MB`;

function planCard(env, k, p) {
  const feats = [`${gb(p.bytes)} for your songs`, `Up to ${p.songs.toLocaleString('en-US')} songs`,
    'Review and set cues on your phone, Mac on or off', ...(p.features || []).map(f => FEATURES[f] || f)];
  return `<div class="plan"><b>${esc(p.name)}</b>${p.price ? ` <span class="price">${esc(p.price)}</span>` : ''}
    <ul>${feats.map(f => `<li>${esc(f)}</li>`).join('')}</ul></div>`;
}

/** GET /: what it is, the plans, Get started. */
export function landing(env) {
  const ps = Object.entries(plans(env)).filter(([k]) => k === 'free' || prices(env)[k] || !on(env));
  return page('The Crate', `<p>Your DJ library on your phone. Review and set cues anywhere, with your Mac off or no
    signal at all; every change lands back in rekordbox, Engine DJ and Serato on your Mac.</p>
    ${ps.map(([k, p]) => planCard(env, k, p)).join('')}
    <a class="btn go" href="/signin?next=/account">Get started</a>
    <p class="small">No password. Your music stays in your own private space; nobody else can see or play it.</p>`,
  200, {}, STYLE);
}

/** GET /account: the plan, the space used, Upgrade or Manage billing, the phone, sign out. */
export async function account(req, env, user) {
  const p = plan(env, user.plan), paid = new URL(req.url).searchParams.get('paid') === '1';
  const ups = on(env) ? Object.entries(plans(env)).filter(([k]) => prices(env)[k] && k !== user.plan) : [];
  const isFree = p === plan(env, 'free'), hasCust = on(env) && await customerOf(env, user);
  return page('Your account', `<p>${esc(user.email || '')}</p>
    ${paid && isFree ? '<p class="note">Payment received. Your plan switches on in a moment: reload this page.</p>' : ''}
    <div class="plan"><b>${esc(p.name)}</b> · ${gb(user.bytes_used)} of ${gb(p.bytes)} used</div>
    ${isFree ? ups.map(([k, q]) => `<form method="post" action="/billing/checkout"><input type="hidden" name="plan" value="${esc(k)}">
      <button>Upgrade to ${esc(q.name)}${q.price ? ` · ${esc(q.price)}` : ''}</button></form>${planCard(env, k, q)}`).join('') : ''}
    ${hasCust ? '<form method="post" action="/billing/portal"><button class="plain">Manage billing</button></form>' : ''}
    ${test(env) ? '<p class="small">Test mode: no real money. Card 4242 4242 4242 4242, any future date, any CVC.</p>' : ''}
    <a class="btn" href="/m/">Open The Crate on this phone</a>
    <form method="post" action="/auth/signout"><button class="plain">Sign out</button></form>`, 200, {}, STYLE);
}

const STYLE = `.plan{border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin:12px 0;background:var(--card)}
.plan ul{margin:8px 0 0;padding-left:18px;color:var(--mut);font-size:14px}.price{color:var(--mut)}
.go{background:var(--acc);color:#fff;border:0}button.plain{background:var(--card);color:var(--fg);border:1px solid var(--line)}
.note{background:var(--card);border-left:3px solid var(--acc);padding:8px 12px}`;
