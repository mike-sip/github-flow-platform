# Étape 1 : installation des dépendances (npm n'est nécessaire qu'ici)
FROM node:24-alpine@sha256:a34ab6d7f6f4813f4d0c5469d74685604b962fbdbf5793a7bc7b4998ecb867c8 AS deps
WORKDIR /app
COPY package.json package-lock.json ./
# mkdir : l'app n'a (pour l'instant) aucune dépendance, node_modules doit exister pour le COPY
RUN npm ci --omit=dev && npm cache clean --force && mkdir -p node_modules

# Étape 2 : image finale, sans gestionnaire de paquets.
# npm, yarn et corepack sont livrés avec l'image node mais inutiles à l'exécution :
# leurs dépendances embarquées (undici, brace-expansion...) sont la principale
# source de CVE signalées par Trivy. On les retire : moins de surface d'attaque.
FROM node:24-alpine@sha256:a34ab6d7f6f4813f4d0c5469d74685604b962fbdbf5793a7bc7b4998ecb867c8
RUN rm -rf /usr/local/lib/node_modules /usr/local/bin/npm /usr/local/bin/npx \
      /usr/local/bin/corepack /usr/local/bin/yarn /usr/local/bin/yarnpkg /opt/yarn-*

ENV NODE_ENV=production
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY package.json ./
COPY src ./src

USER node
EXPOSE 3000 9091
CMD ["node", "src/server.js"]
