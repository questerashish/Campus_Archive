import { spawnSync } from 'child_process';
import fs from 'fs';
import path from 'path';

const root = process.cwd();
const pyPkgs = path.join(root, '.python_packages');
const env = { ...process.env };
if (fs.existsSync(pyPkgs)) {
  env.PYTHONPATH = env.PYTHONPATH ? `${pyPkgs}${path.delimiter}${env.PYTHONPATH}` : pyPkgs;
}

function findPython() {
  const candidates =
    process.platform === 'win32'
      ? [
          ...(env.DJANGO_PYTHON ? [[env.DJANGO_PYTHON, []]] : []),
          ['python', []],
          ['py', ['-3']],
          ['python3', []],
        ]
      : [
          ...(env.DJANGO_PYTHON ? [[env.DJANGO_PYTHON, []]] : []),
          ['python3', []],
          ['python', []],
        ];
  for (const [bin, prefixArgs] of candidates) {
    const res = spawnSync(
      bin,
      [...prefixArgs, '-c', 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'],
      { env, stdio: 'ignore', windowsHide: true }
    );
    if (res.status === 0) {
      return [bin, prefixArgs];
    }
  }
  console.error('[ERROR] Python 3.10+ not found on PATH.');
  process.exit(1);
}

const args = process.argv.slice(2);
const [pyBin, pyPrefix] = findPython();
const res = spawnSync(pyBin, [...pyPrefix, ...args], {
  env,
  stdio: 'inherit',
  windowsHide: false,
});
process.exit(res.status ?? 1);
