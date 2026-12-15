// Plans, their storage, their features and their price label, as config: PLANS (JSON) in the environment overrides
// these defaults. Which Stripe price is which plan: STRIPE_PRICES (JSON, {"pro": "price_..."}).
const GB = 1024 ** 3;
export const DEFAULT_PLANS = {
  free: {name: 'Free', bytes: 2 * GB, songs: 300, features: [], price: ''},
  pro: {name: 'Pro', bytes: 200 * GB, songs: 50000, features: ['offline'], price: ''},
};

/** What a paid feature is called on the pages. */
export const FEATURES = {offline: 'Take songs along: play and set cues with no signal'};

export function plans(env) {
  if (!env.PLANS) return DEFAULT_PLANS;
  try {
    const mine = JSON.parse(env.PLANS), out = {...DEFAULT_PLANS};
    for (const [k, v] of Object.entries(mine)) out[k] = {...(DEFAULT_PLANS[k] || DEFAULT_PLANS.free), ...v};
    return out;
  } catch {
    return DEFAULT_PLANS;
  }
}

/** A user's plan (an unknown plan name counts as free). */
export const plan = (env, name) => plans(env)[name] || plans(env).free;

/** Whether a plan includes a paid feature. */
export const allows = (env, name, feature) => (plan(env, name).features || []).includes(feature);
