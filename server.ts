import 'dotenv/config';
import { ChildProcess, spawn, spawnSync } from 'child_process';
import express, { Request, Response } from 'express';
import fs from 'fs';
import http from 'http';
import path from 'path';

const DJANGO_BACKEND_PORT = Number(process.env.DJANGO_PORT || 8001);
const PORT = Number(process.env.PORT || 3000);
let djangoChild: ChildProcess | null = null;
let isShuttingDown = false;

function buildDjangoEnv(): NodeJS.ProcessEnv {
  const env = { ...process.env };
  const pyPkgs = path.resolve(process.cwd(), '.python_packages');
  if (fs.existsSync(pyPkgs)) {
    env.PYTHONPATH = env.PYTHONPATH ? `${pyPkgs}${path.delimiter}${env.PYTHONPATH}` : pyPkgs;
  }
  return env;
}

function resolvePythonExecutable(env: NodeJS.ProcessEnv): { bin: string; prefixArgs: string[] } {
  const candidates: Array<{ bin: string; prefixArgs: string[] }> = [];
  if (env.DJANGO_PYTHON) {
    candidates.push({ bin: env.DJANGO_PYTHON, prefixArgs: [] });
  }
  const venvPy =
    process.platform === 'win32'
      ? path.resolve(process.cwd(), '.venv', 'Scripts', 'python.exe')
      : path.resolve(process.cwd(), '.venv', 'bin', 'python');
  if (fs.existsSync(venvPy)) {
    candidates.push({ bin: venvPy, prefixArgs: [] });
  }
  if (process.platform === 'win32') {
    candidates.push({ bin: 'python', prefixArgs: [] });
    candidates.push({ bin: 'py', prefixArgs: ['-3'] });
    candidates.push({ bin: 'python3', prefixArgs: [] });
  } else {
    candidates.push({ bin: 'python3', prefixArgs: [] });
    candidates.push({ bin: 'python', prefixArgs: [] });
  }

  for (const cand of candidates) {
    const probe = spawnSync(
      cand.bin,
      [...cand.prefixArgs, '-c', 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'],
      { env, stdio: 'ignore', windowsHide: true }
    );
    if (probe.status === 0) {
      return cand;
    }
  }
  return process.platform === 'win32'
    ? { bin: 'python', prefixArgs: [] }
    : { bin: 'python3', prefixArgs: [] };
}

function ensureLocalOllamaRunning(): void {
  const probe = http.get('http://127.0.0.1:11434/api/tags', (res) => {
    res.resume();
  });
  probe.setTimeout(1200, () => probe.destroy());
  probe.on('error', () => {
    const olProc = spawn('ollama', ['serve'], {
      env: { ...process.env },
      stdio: 'ignore',
      detached: true,
      windowsHide: true,
    });
    olProc.on('error', () => {});
    olProc.unref();
  });
}

export function spawnDjangoServer(): void {
  if (isShuttingDown) {
    return;
  }
  const env = buildDjangoEnv();
  const { bin, prefixArgs } = resolvePythonExecutable(env);

  spawnSync(bin, [...prefixArgs, 'manage.py', 'migrate', '--noinput'], {
    env,
    stdio: 'inherit',
    windowsHide: true,
  });
  const djProc = spawn(
    bin,
    [...prefixArgs, '-m', 'campusvault_django.wsgi_server'],
    {
      env: {
        ...env,
        DJANGO_HOST: '127.0.0.1',
        DJANGO_PORT: String(DJANGO_BACKEND_PORT),
      },
      stdio: 'inherit',
      windowsHide: true,
    }
  );
  djangoChild = djProc;
  djProc.on('error', (err) => {
    console.warn('Django 5.1.9 WSGI warning:', err.message);
  });
  djProc.on('exit', (code) => {
    if (djangoChild === djProc) {
      djangoChild = null;
    }
    if (!isShuttingDown && code !== 0) {
      setTimeout(() => spawnDjangoServer(), 1000);
    }
  });
}

function shutdownChildren(): void {
  isShuttingDown = true;
  if (djangoChild && !djangoChild.killed) {
    try {
      djangoChild.kill();
    } catch {
      // ignore
    }
  }
}
process.on('SIGINT', () => {
  shutdownChildren();
  process.exit(0);
});
process.on('SIGTERM', () => {
  shutdownChildren();
  process.exit(0);
});

function forwardToDjango(req: Request, res: Response, attempt = 0): void {
  if (res.headersSent || res.writableEnded || res.destroyed) {
    return;
  }

  const headers: http.OutgoingHttpHeaders = { ...req.headers };
  delete headers['connection'];
  delete headers['keep-alive'];
  headers['host'] = `127.0.0.1:${DJANGO_BACKEND_PORT}`;

  let settled = false;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;
  let clientClosed = false;

  const proxyReq = http.request(
    {
      hostname: '127.0.0.1',
      port: DJANGO_BACKEND_PORT,
      path: req.originalUrl,
      method: req.method,
      headers,
      timeout: 180000,
    },
    (proxyRes) => {
      if (settled || clientClosed || res.headersSent || res.writableEnded || res.destroyed) {
        proxyRes.resume();
        return;
      }
      settled = true;
      try {
        res.status(proxyRes.statusCode || 200);
        Object.entries(proxyRes.headers).forEach(([k, v]) => {
          if (
            v !== undefined &&
            k.toLowerCase() !== 'transfer-encoding' &&
            !res.headersSent &&
            !res.writableEnded
          ) {
            res.setHeader(k, v as string | string[]);
          }
        });
        if (!res.headersSent && !res.writableEnded) {
          res.setHeader('X-Content-Type-Options', 'nosniff');
          res.setHeader('Referrer-Policy', 'no-referrer');
        }
      } catch {
        proxyRes.resume();
        return;
      }
      proxyRes.on('error', () => {
        if (!res.writableEnded && !res.destroyed) {
          res.destroy();
        }
      });
      proxyRes.pipe(res);
    }
  );

  const cleanupOnClose = (): void => {
    clientClosed = true;
    if (retryTimer) {
      clearTimeout(retryTimer);
      retryTimer = null;
    }
    if (!settled && !proxyReq.destroyed) {
      proxyReq.destroy();
    }
  };
  res.once('close', () => {
    if (!res.writableFinished) {
      cleanupOnClose();
    }
  });

  proxyReq.on('timeout', () => {
    proxyReq.destroy(new Error('DJANGO_UPSTREAM_TIMEOUT'));
  });

  proxyReq.on('error', () => {
    if (settled || clientClosed || res.headersSent || res.writableEnded || res.destroyed) {
      return;
    }
    if (req.readable && !req.readableEnded && attempt < 15) {
      retryTimer = setTimeout(() => {
        retryTimer = null;
        forwardToDjango(req, res, attempt + 1);
      }, 250);
      return;
    }
    settled = true;
    res.status(502).json({ error: 'DJANGO_SERVER_STARTING' });
  });

  if (req.method === 'GET' || req.method === 'HEAD') {
    proxyReq.end();
  } else {
    req.pipe(proxyReq);
  }
}

function startServer(): void {
  ensureLocalOllamaRunning();
  spawnDjangoServer();

  const app = express();
  app.disable('x-powered-by');
  app.use('/src/assets', express.static(path.resolve(process.cwd(), 'src/assets')));
  app.use('/static', express.static(path.resolve(process.cwd(), 'archive/static')));
  app.use('/static', express.static(path.resolve(process.cwd(), 'src/assets')));
  app.use('/public', express.static(path.resolve(process.cwd(), 'public')));

  app.use((req: Request, res: Response) => {
    forwardToDjango(req, res);
  });

  app.listen(PORT, '0.0.0.0', () => {
    console.log(`Django 5.1.9 streaming gateway listening on port ${PORT} -> 127.0.0.1:${DJANGO_BACKEND_PORT}`);
  });
}

startServer();
