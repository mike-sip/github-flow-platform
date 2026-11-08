import http from 'node:http';
import { createMetrics, routeLabel } from './metrics.js';

const escapeHtml = (value) =>
  String(value).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  })[c]);

/**
 * Crée le serveur HTTP de l'app. La config vient de l'environnement
 * (injectée par le chart Helm) mais peut être surchargée pour les tests.
 */
export function createApp(config = {}) {
  const info = {
    environment: config.environment ?? process.env.APP_ENV ?? 'local',
    version: config.version ?? process.env.APP_VERSION ?? 'dev',
    prNumber: config.prNumber ?? process.env.PR_NUMBER ?? '',
    hostname: config.hostname ?? process.env.HOSTNAME ?? 'localhost',
    startedAt: new Date().toISOString(),
  };
  const metrics = config.metrics ?? createMetrics(info);

  const server = http.createServer((req, res) => {
    const { pathname } = new URL(req.url, 'http://localhost');

    // Chaque réponse est comptée (méthode, route, statut) et chronométrée.
    const start = process.hrtime.bigint();
    res.on('finish', () => {
      const seconds = Number(process.hrtime.bigint() - start) / 1e9;
      metrics.observe(req.method, routeLabel(pathname), res.statusCode, seconds);
    });

    if (pathname === '/healthz') {
      res.writeHead(200, { 'content-type': 'text/plain; charset=utf-8' });
      return res.end('ok');
    }

    if (pathname === '/api/info') {
      res.writeHead(200, { 'content-type': 'application/json; charset=utf-8' });
      return res.end(JSON.stringify(info));
    }

    if (pathname === '/') {
      const badge = info.prNumber
        ? `Preview de la PR #${escapeHtml(info.prNumber)}`
        : escapeHtml(info.environment);
      res.writeHead(200, { 'content-type': 'text/html; charset=utf-8' });
      return res.end(`<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Demo app</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 40rem; margin: 4rem auto; padding: 0 1rem; }
    .badge { display: inline-block; padding: .25rem .75rem; border-radius: 999px; background: #e0e7ff; color: #3730a3; }
    dl { display: grid; grid-template-columns: max-content 1fr; gap: .5rem 1rem; }
    dt { color: #6b7280; }
  </style>
</head>
<body>
  <h1>Hello depuis ma première preview 🚀</h1>
  <p><span class="badge">${badge}</span></p>
  <dl>
    <dt>Environnement</dt><dd>${escapeHtml(info.environment)}</dd>
    <dt>Version</dt><dd><code>${escapeHtml(info.version)}</code></dd>
    <dt>Pod</dt><dd><code>${escapeHtml(info.hostname)}</code></dd>
    <dt>Démarré</dt><dd>${escapeHtml(info.startedAt)}</dd>
  </dl>
</body>
</html>`);
    }

    res.writeHead(404, { 'content-type': 'text/plain; charset=utf-8' });
    return res.end('not found');
  });

  // Exposé pour server.js (serveur /metrics séparé) et pour les tests.
  server.metrics = metrics;
  return server;
}
