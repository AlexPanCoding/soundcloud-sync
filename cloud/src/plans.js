// Plans and their storage, as config: PLANS (JSON) in the environment overrides these defaults.
const GB = 1024 ** 3;
export const DEFAULT_PLANS = {
  free: {name: 'Free', bytes: 2 * GB, songs: 300},
  pro: {name: 'Pro', bytes: 200 * GB, songs: 50000},
};

export function plans(env) {
  if (!env.PLANS) return DEFAULT_PLANS;
  try {
    return {...DEFAULT_PLANS, ...JSON.parse(env.PLANS)};
  } catch {
    return DEFAULT_PLANS;
  }
}

/** A user's plan (an unknown plan name counts as free). */
export const plan = (env, name) => plans(env)[name] || plans(env).free;
