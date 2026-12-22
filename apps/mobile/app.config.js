// app.json plus where to sign in, read from the repo's .env so the API and the app share one setting.
// Only these two values are picked out: everything here ends up in the app, where anyone can read it.
const { existsSync, readFileSync } = require('node:fs');
const { join } = require('node:path');
const { parseEnv } = require('node:util');

module.exports = ({ config }) => {
  const file = join(__dirname, '../../.env');
  const env = { ...(existsSync(file) ? parseEnv(readFileSync(file, 'utf8')) : {}), ...process.env };
  const key = env.SUPABASE_PUBLISHABLE_KEY || null;
  if (key?.startsWith('sb_secret_')) {
    throw new Error('SUPABASE_PUBLISHABLE_KEY holds a secret key. Use the one that starts with sb_publishable_.');
  }
  return { ...config, extra: { ...config.extra, supabaseUrl: env.SUPABASE_URL || null, supabaseKey: key } };
};
