import { createApp } from './app.js';
import { createMetricsServer } from './metrics.js';

const port = Number(process.env.PORT ?? 3000);
// Port dédié aux métriques : collecté dans le cluster, jamais routé publiquement.
const metricsPort = Number(process.env.METRICS_PORT ?? 9091);

const server = createApp();
const metricsServer = createMetricsServer(server.metrics);

server.listen(port, () => {
  console.log(`demo-app à l'écoute sur :${port}`);
});
metricsServer.listen(metricsPort, () => {
  console.log(`métriques sur :${metricsPort}/metrics`);
});

// Arrêt propre : Kubernetes envoie SIGTERM avant de tuer le pod.
for (const signal of ['SIGTERM', 'SIGINT']) {
  process.on(signal, () => {
    console.log(`${signal} reçu, arrêt en cours…`);
    metricsServer.close();
    server.close(() => process.exit(0));
    setTimeout(() => process.exit(1), 10_000).unref();
  });
}
