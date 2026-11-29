import { test } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { once } from "node:events";
import { proxyRequest } from "./local-https-proxy.mjs";

async function listen(server) {
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  return server.address().port;
}

test("preserves callback path, method, body and Origin without logging credentials", async (t) => {
  const upstream = http.createServer(async (req, res) => {
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    res.writeHead(201, { "content-type": "application/json", "set-cookie": "session=fixture; Secure; HttpOnly" });
    res.end(JSON.stringify({ url: req.url, method: req.method, origin: req.headers.origin, proto: req.headers["x-forwarded-proto"], body: Buffer.concat(chunks).toString() }));
  });
  const port = await listen(upstream);
  const gateway = http.createServer((req, res) => proxyRequest(req, res, port));
  const gatewayPort = await listen(gateway);
  t.after(() => { gateway.close(); upstream.close(); });
  const logs = [];
  t.mock.method(console, "log", (...args) => logs.push(args));
  t.mock.method(console, "error", (...args) => logs.push(args));
  const response = await fetch(`http://127.0.0.1:${gatewayPort}/api/callback/?code=secret-fixture&state=state-fixture`, { method: "POST", headers: { Origin: "https://localhost:5174", "content-type": "application/json" }, body: '{"token":"body-fixture"}' });
  assert.equal(response.status, 201);
  assert.equal(response.headers.get("set-cookie"), "session=fixture; Secure; HttpOnly");
  assert.deepEqual(await response.json(), { url: "/api/callback/?code=secret-fixture&state=state-fixture", method: "POST", origin: "https://localhost:5174", proto: "https", body: '{"token":"body-fixture"}' });
  assert.deepEqual(logs, []);
});

test("rejects absolute request targets rather than acting as an open proxy", async () => {
  let status;
  let message;
  proxyRequest({ url: "https://external.invalid/token" }, { writeHead(value) { status = value; return this; }, end(value) { message = value; } });
  assert.equal(status, 400);
  assert.equal(message, "Invalid request target");
});
