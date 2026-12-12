import { spawn, type ChildProcess } from 'node:child_process';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.dirname(fileURLToPath(import.meta.url));
const PORT = Number(process.env.PORT || 3000);
const PYTHON_PORT = Number(process.env.SELVA_PORT || 8768);

let pyProcess: ChildProcess | null = null;
let shuttingDown = false;

function startPython(): ChildProcess {
  const child = spawn('python3', ['-u', path.join(ROOT, 'server.py'), '--port', String(PYTHON_PORT)], {
    cwd: ROOT,
    env: {
      ...process.env,
      SELVA_PORT: String(PYTHON_PORT),
      SELVA_ALLOW_PROXY: '1',
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  child.stdout?.on('data', (chunk: Buffer) => {
    process.stdout.write(`[python] ${chunk.toString()}`);
  });
  child.stderr?.on('data', (chunk: Buffer) => {
    process.stderr.write(`[python] ${chunk.toString()}`);
  });
  child.on('exit', (code) => {
    if (!shuttingDown) {
      console.error(`Python backend exited unexpectedly (${code}). Restarting...`);
      setTimeout(() => {
        if (!shuttingDown) pyProcess = startPython();
      }, 500);
    }
  });
  return child;
}

async function waitForBackend(timeoutMs = 10000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const ok = await new Promise<boolean>((resolve) => {
      const req = http.get(
        { host: '127.0.0.1', port: PYTHON_PORT, path: '/health', headers: { Host: `127.0.0.1:${PYTHON_PORT}` } },
        (res) => {
          res.resume();
          resolve(res.statusCode === 200);
        },
      );
      req.on('error', () => resolve(false));
      req.setTimeout(500, () => {
        req.destroy();
        resolve(false);
      });
    });
    if (ok) return;
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error('Python Selva API backend did not become ready in time.');
}

function proxyRequest(req: http.IncomingMessage, res: http.ServerResponse): void {
  const headers: Record<string, string | string[] | undefined> = {
    ...req.headers,
    host: `127.0.0.1:${PYTHON_PORT}`,
  };
  if (req.headers['x-forwarded-proto']) {
    headers['x-forwarded-proto'] = req.headers['x-forwarded-proto'];
  }

  const upstream = http.request(
    {
      host: '127.0.0.1',
      port: PYTHON_PORT,
      path: req.url || '/',
      method: req.method || 'GET',
      headers,
    },
    (upRes) => {
      res.writeHead(upRes.statusCode || 502, upRes.headers);
      upRes.pipe(res);
    },
  );

  upstream.on('error', () => {
    if (!res.headersSent) {
      res.writeHead(502, { 'Content-Type': 'application/json; charset=utf-8' });
    }
    res.end(JSON.stringify({ error: 'Selva API backend unavailable' }));
  });

  req.pipe(upstream);
}

pyProcess = startPython();

await waitForBackend();

const server = http.createServer(proxyRequest);

server.listen(PORT, '0.0.0.0', () => {
  console.log(`Selva API Gateway preview proxy listening on http://0.0.0.0:${PORT} -> 127.0.0.1:${PYTHON_PORT}`);
});

function shutdown() {
  shuttingDown = true;
  server.close(() => {
    if (pyProcess && !pyProcess.killed) {
      pyProcess.kill('SIGTERM');
    }
    process.exit(0);
  });
  setTimeout(() => {
    if (pyProcess && !pyProcess.killed) pyProcess.kill('SIGKILL');
    process.exit(0);
  }, 2000).unref();
}

process.on('SIGINT', shutdown);
process.on('SIGTERM', shutdown);
