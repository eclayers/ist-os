FROM node:22.14.0-alpine3.21 AS builder

WORKDIR /app

COPY package.json tsconfig.json tsconfig.build.json ./
COPY src ./src

RUN node -e "const fs=require('fs');const p=JSON.parse(fs.readFileSync('package.json','utf8'));delete p.devDependencies;fs.writeFileSync('package.json',JSON.stringify(p,null,2));" \
  && npm install --omit=dev --no-audit --no-fund \
  && npm install --no-save typescript@^5.8.3 @types/node@^22.10.0 @types/pg@^8.11.11 \
  && npx tsc -p tsconfig.build.json

FROM node:22.14.0-alpine3.21

WORKDIR /app

COPY --from=builder /app/package.json ./package.json
COPY --from=builder /app/node_modules ./node_modules
COPY --from=builder /app/dist ./dist

RUN chown -R node:node /app

USER node

EXPOSE 1234 1235
CMD ["node", "dist/index.js"]
