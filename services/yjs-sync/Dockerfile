FROM node:22.14.0-alpine3.21

WORKDIR /app

COPY package.json tsconfig.json tsconfig.build.json ./
COPY src ./src

RUN npm install --omit=dev --ignore-scripts=false --no-audit --no-fund \
  && npm install --no-save typescript@^5.8.0 @types/node@^22.10.0 \
  && npx tsc -p tsconfig.build.json \
  && rm -rf src tsconfig.json tsconfig.build.json \
  && chown -R node:node /app

USER node

EXPOSE 1234 1235
CMD ["node", "dist/index.js"]
