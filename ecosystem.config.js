const fs = require('fs');
const os = require('os');
const path = require('path');

// Every path here is absolute. This file is loaded from wherever it was copied: forge's
// deploy reads it out of git into a temporary directory and starts it with a clean
// environment (pm2-recreate.sh), so nothing may depend on __dirname or the caller's env.
//
// The env file lives outside the code: ~/.secrets/agent-bus.env (0600), KEY=value lines in
// the format of .env.example. It used to be .env beside this file, which put a secret in the
// checkout. A missing file means every value below takes its default, and an empty
// NATS_AGENT_BUS_PASSWORD, which disables NATS publishing (the JSONL log still works).
const envVars = {};
const envFile = path.join(os.homedir(), '.secrets', 'agent-bus.env');
if (fs.existsSync(envFile)) {
  fs.readFileSync(envFile, 'utf-8').split('\n').forEach(line => {
    const m = line.match(/^([^#\s][^=]*)=(.*)/);
    if (m) envVars[m[1].trim()] = m[2].trim();
  });
}

// The release forge-deploy builds: /opt/venvs/agent-bus/releases/<sha>, with `current`
// pointing at the live one. agent-bus is installed in it as a wheel, so the modules are
// importable by name and `-I` keeps the cwd and PYTHON* variables out of sys.path. -I also
// implies -E, which ignores PYTHONUNBUFFERED, hence -u. PM2 resolves `script` once, at
// start, so a new release needs a restart, and a change to this file needs a recreate.
const ROOT = '/opt/venvs/agent-bus';

module.exports = {
  // Only the server. reconcile (every 5 min) and cleanup (daily) run from cron
  // (`python3 -I -u -m reconcile`, `python3 -I -m cleanup`); the PM2 entries this file
  // used to carry for them were never started, and loading the whole file would have run
  // both jobs twice.
  apps: [
    {
      name: 'agent-bus',
      script: path.join(ROOT, 'current', 'bin', 'python3'),
      args: ['-I', '-u', '-m', 'server'],
      interpreter: 'none',
      cwd: ROOT,
      autorestart: true,
      watch: false,
      max_restarts: 10,
      exp_backoff_restart_delay_ms: 5000,
      env: {
        PYTHONUNBUFFERED: '1',
        NTFY_URL: envVars.NTFY_URL || '',
        NATS_URL: envVars.NATS_URL || 'nats://localhost:4222',
        NATS_AGENT_BUS_USER: envVars.NATS_AGENT_BUS_USER || 'agent-bus',
        NATS_AGENT_BUS_PASSWORD: envVars.NATS_AGENT_BUS_PASSWORD || '',
        AGENT_BUS_COMMS_DIR: envVars.AGENT_BUS_COMMS_DIR || '',
        AGENT_BUS_VERIFY_SIGNATURES: envVars.AGENT_BUS_VERIFY_SIGNATURES || 'warn',
        AGENT_BUS_STRICT_VOCAB: envVars.AGENT_BUS_STRICT_VOCAB || 'warn',
        AGENT_BUS_SIG_MAX_AGE: envVars.AGENT_BUS_SIG_MAX_AGE || '',
        AGENT_BUS_FEDERATION: envVars.AGENT_BUS_FEDERATION || '',
        AGENT_BUS_FEDERATION_INTERVAL: envVars.AGENT_BUS_FEDERATION_INTERVAL || '',
        AGENT_BUS_FEDERATION_MAX_EVENTS: envVars.AGENT_BUS_FEDERATION_MAX_EVENTS || '',
        AGENT_BUS_FEDERATION_MAX_SECONDS: envVars.AGENT_BUS_FEDERATION_MAX_SECONDS || '',
        // Only this app drains outboxes. The stdio children the brokers spawn do not
        // carry the variable, so they never contend for the drain lock.
        AGENT_BUS_OUTBOXES: envVars.AGENT_BUS_OUTBOXES || '',
        AGENT_BUS_OUTBOX_INTERVAL: envVars.AGENT_BUS_OUTBOX_INTERVAL || '',
      },
    },
  ],
};
