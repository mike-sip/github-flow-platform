import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { createApp } from '../src/app.js';
import { createMetrics, createMetricsServer, routeLabel } from '../src/metrics.js';

let server;
let baseUrl;

before(async () => {
  server = createApp({ environment: 'test', version: 'abc123', prNumber: '42', hostname: 'pod-1' });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  baseUrl = `http://127.0.0.1:${server.address().port}`;
});

after(async () => {
  server.closeAllConnections();
  await new Promise((resolve) => server.close(resolve));
});

test('GET /healthz répond ok', async () => {
  const res = await fetch(`${baseUrl}/healthz`);
  assert.equal(res.status, 200);
  assert.equal(await res.text(), 'ok');
});

test('GET /api/info expose la version et la PR', async () => {
  const res = await fetch(`${baseUrl}/api/info`);
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.environment, 'test');
  assert.equal(body.version, 'abc123');
  assert.equal(body.prNumber, '42');
});

test('GET / affiche le badge de preview', async () => {
  const res = await fetch(`${baseUrl}/`);
  assert.equal(res.status, 200);
  assert.match(await res.text(), /Preview de la PR #42/);
});

test('les valeurs sont échappées dans le HTML', async () => {
  const evil = createApp({ environment: '<script>x</script>', prNumber: '' });
  await new Promise((resolve) => evil.listen(0, '127.0.0.1', resolve));
  try {
    const html = await (await fetch(`http://127.0.0.1:${evil.address().port}/`)).text();
    assert.ok(!html.includes('<script>x</script>'));
    assert.ok(html.includes('&lt;script&gt;'));
  } finally {
    evil.closeAllConnections();
    await new Promise((resolve) => evil.close(resolve));
  }
});

test('route inconnue → 404', async () => {
  const res = await fetch(`${baseUrl}/nope`);
  assert.equal(res.status, 404);
});

// --- Métriques ---

test('les requêtes sont comptées par méthode, route et statut', async () => {
  await fetch(`${baseUrl}/api/info`);
  await fetch(`${baseUrl}/une/page/inconnue`);
  await new Promise((resolve) => setImmediate(resolve)); // laisse passer l'événement "finish"
  const text = server.metrics.render();
  assert.match(text, /http_requests_total\{method="GET",route="\/api\/info",status="200"\} \d+/);
  // Les chemins inconnus sont regroupés : pas une série par URL
  assert.match(text, /http_requests_total\{method="GET",route="other",status="404"\} \d+/);
  assert.ok(!text.includes('une/page/inconnue'));
});

test('app_info expose la version et l\'environnement', () => {
  assert.match(
    server.metrics.render(),
    /app_info\{version="abc123",environment="test",pr_number="42"\} 1/,
  );
});

test('l\'histogramme de latence est cumulatif', () => {
  const metrics = createMetrics();
  metrics.observe('GET', '/', 200, 0.02);
  metrics.observe('GET', '/', 200, 3);
  const text = metrics.render();
  assert.match(text, /http_request_duration_seconds_bucket\{method="GET",route="\/",le="0.005"\} 0/);
  assert.match(text, /http_request_duration_seconds_bucket\{method="GET",route="\/",le="0.025"\} 1/);
  assert.match(text, /http_request_duration_seconds_bucket\{method="GET",route="\/",le="5"\} 2/);
  assert.match(text, /http_request_duration_seconds_bucket\{method="GET",route="\/",le="\+Inf"\} 2/);
  assert.match(text, /http_request_duration_seconds_count\{method="GET",route="\/"\} 2/);
});

test('routeLabel ne garde que les routes connues', () => {
  assert.equal(routeLabel('/api/info'), '/api/info');
  assert.equal(routeLabel('/wp-admin.php'), 'other');
});

test('le serveur de métriques sert /metrics (et rien d\'autre)', async () => {
  const metricsServer = createMetricsServer(createMetrics({ version: 'v1' }));
  await new Promise((resolve) => metricsServer.listen(0, '127.0.0.1', resolve));
  const url = `http://127.0.0.1:${metricsServer.address().port}`;
  try {
    const res = await fetch(`${url}/metrics`);
    assert.equal(res.status, 200);
    assert.match(res.headers.get('content-type'), /text\/plain; version=0.0.4/);
    assert.match(await res.text(), /# TYPE http_requests_total counter/);
    assert.equal((await fetch(`${url}/`)).status, 404);
  } finally {
    metricsServer.closeAllConnections();
    await new Promise((resolve) => metricsServer.close(resolve));
  }
});
