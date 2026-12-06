import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { Server } from "@hocuspocus/server";

const port = Number(process.env.PORT ?? "1234");
const healthPort = Number(process.env.HEALTH_PORT ?? "1235");

const hocuspocus = new Server({
  port,
  name: "ist-os-yjs-sync",
});

const healthServer = createServer((req: IncomingMessage, res: ServerResponse) => {
  if (req.url === "/health") {
    res.writeHead(200, { "content-type": "application/json" });
    res.end(JSON.stringify({ status: "ok", service: "yjs-sync" }));
    return;
  }
  res.writeHead(404);
  res.end();
});

async function main(): Promise<void> {
  await hocuspocus.listen();
  healthServer.listen(healthPort, "0.0.0.0");
}

void main();
