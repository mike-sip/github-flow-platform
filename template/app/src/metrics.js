import http from 'node:http';

// Métriques au format texte Prometheus, sans dépendance externe.
// Collectées par vmagent (VMServiceScrape du chart) sur un port dédié,
// jamais exposé publiquement par la route Gateway.

const BUCKETS = [0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5];
const KNOWN_ROUTES = new Set(['/', '/healthz', '/api/info']);

/** Ramène un chemin à une route connue : évite une explosion du nombre de séries. */
export const routeLabel = (pathname) => (KNOWN_ROUTES.has(pathname) ? pathname : 'other');

const escapeLabel = (value) =>
  String(value).replace(/\\/g, '\\\\').replace(/\n/g, '\\n').replace(/"/g, '\\"');

const formatLabels = (labels) => {
  const entries = Object.entries(labels);
  if (entries.length === 0) return '';
  return `{${entries.map(([k, v]) => `${k}="${escapeLabel(v)}"`).join(',')}}`;
};

export function createMetrics(info = {}) {
  const requests = new Map(); // method+route+status -> compteur
  const durations = new Map(); // method+route -> histogramme
  const startTime = Date.now() / 1000;

  return {
    observe(method, route, status, seconds) {
      const reqLabels = { method, route, status: String(status) };
      const reqKey = JSON.stringify(reqLabels);
      const counter = requests.get(reqKey) ?? { labels: reqLabels, value: 0 };
      counter.value += 1;
      requests.set(reqKey, counter);

      const durLabels = { method, route };
      const durKey = JSON.stringify(durLabels);
      const hist = durations.get(durKey) ?? {
        labels: durLabels,
        buckets: BUCKETS.map(() => 0),
        sum: 0,
        count: 0,
      };
      BUCKETS.forEach((le, i) => {
        if (seconds <= le) hist.buckets[i] += 1;
      });
      hist.sum += seconds;
      hist.count += 1;
      durations.set(durKey, hist);
    },

    render() {
      const lines = [];
      const { rss, heapUsed } = process.memoryUsage();

      lines.push('# HELP app_info Version et environnement de l\'application (valeur toujours 1).');
      lines.push('# TYPE app_info gauge');
      lines.push(
        `app_info${formatLabels({
          version: info.version ?? '',
          environment: info.environment ?? '',
          pr_number: info.prNumber ?? '',
        })} 1`,
      );

      lines.push('# HELP http_requests_total Nombre de requêtes HTTP traitées.');
      lines.push('# TYPE http_requests_total counter');
      for (const { labels, value } of requests.values()) {
        lines.push(`http_requests_total${formatLabels(labels)} ${value}`);
      }

      lines.push('# HELP http_request_duration_seconds Durée de traitement des requêtes HTTP.');
      lines.push('# TYPE http_request_duration_seconds histogram');
      for (const { labels, buckets, sum, count } of durations.values()) {
        BUCKETS.forEach((le, i) => {
          lines.push(`http_request_duration_seconds_bucket${formatLabels({ ...labels, le })} ${buckets[i]}`);
        });
        lines.push(`http_request_duration_seconds_bucket${formatLabels({ ...labels, le: '+Inf' })} ${count}`);
        lines.push(`http_request_duration_seconds_sum${formatLabels(labels)} ${sum}`);
        lines.push(`http_request_duration_seconds_count${formatLabels(labels)} ${count}`);
      }

      lines.push('# HELP process_start_time_seconds Date de démarrage du processus (epoch).');
      lines.push('# TYPE process_start_time_seconds gauge');
      lines.push(`process_start_time_seconds ${startTime}`);
      lines.push('# HELP process_resident_memory_bytes Mémoire résidente du processus.');
      lines.push('# TYPE process_resident_memory_bytes gauge');
      lines.push(`process_resident_memory_bytes ${rss}`);
      lines.push('# HELP nodejs_heap_used_bytes Tas V8 utilisé.');
      lines.push('# TYPE nodejs_heap_used_bytes gauge');
      lines.push(`nodejs_heap_used_bytes ${heapUsed}`);

      return `${lines.join('\n')}\n`;
    },
  };
}

/** Petit serveur HTTP qui ne sert que /metrics (port dédié). */
export function createMetricsServer(metrics) {
  return http.createServer((req, res) => {
    const { pathname } = new URL(req.url, 'http://localhost');
    if (pathname === '/metrics') {
      res.writeHead(200, { 'content-type': 'text/plain; version=0.0.4; charset=utf-8' });
      return res.end(metrics.render());
    }
    res.writeHead(404, { 'content-type': 'text/plain; charset=utf-8' });
    return res.end('not found');
  });
}
