import { spawnSync } from 'child_process';
import { createRequire } from 'module';

const require = createRequire(import.meta.url);
const tsxCli = require.resolve('tsx/cli');
const env = { ...process.env, NODE_ENV: 'production' };
const res = spawnSync(process.execPath, [tsxCli, 'server.ts'], {
  stdio: 'inherit',
  env,
});
process.exit(res.status ?? 1);
