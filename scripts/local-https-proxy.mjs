import http from "node:http";
import https from "node:https";
import net from "node:net";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { resolve } from "node:path";

// The destination is always local. Incoming URLs can never select an upstream.
export function proxyRequest(req, res, upstreamPort = 5173) {
  if (!req.url?.startsWith("/") || req.url.startsWith("//")) {
    res.writeHead(400).end("Invalid request target");
    return;
  }
  const upstream = http.request({
    hostname: "127.0.0.1", port: upstreamPort, method: req.method, path: req.url,
    headers: { ...req.headers, "x-forwarded-proto": "https" },
  }, (response) => {
    res.writeHead(response.statusCode ?? 502, response.headers);
    response.pipe(res);
  });
  upstream.on("error", () => {
    if (!res.headersSent) res.writeHead(502, { "content-type": "text/plain" });
    res.end("Local TaskFlow server unavailable");
  });
  req.on("aborted", () => upstream.destroy());
  res.on("close", () => upstream.destroy());
  req.pipe(upstream);
}

export function proxyUpgrade(req, socket, head, upstreamPort = 5173) {
  if (!req.url?.startsWith("/") || req.url.startsWith("//")) { socket.destroy(); return; }
  const upstream = net.connect(upstreamPort, "127.0.0.1", () => {
    const headers = { ...req.headers, "x-forwarded-proto": "https" };
    upstream.write(`${req.method} ${req.url} HTTP/${req.httpVersion}\r\n${Object.entries(headers).map(([key, value]) => `${key}: ${Array.isArray(value) ? value.join(", ") : value}`).join("\r\n")}\r\n\r\n`);
    if (head.length) upstream.write(head);
    socket.pipe(upstream).pipe(socket);
  });
  upstream.on("error", () => socket.destroy());
  socket.on("error", () => upstream.destroy());
  socket.on("close", () => upstream.destroy());
  upstream.on("close", () => socket.destroy());
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const root = fileURLToPath(new URL("../", import.meta.url));
    const server = https.createServer({
      cert: readFileSync(process.env.TASKFLOW_HTTPS_CERT ?? resolve(root, "slack-api-spike/certs/localhost.pem")),
      key: readFileSync(process.env.TASKFLOW_HTTPS_KEY ?? resolve(root, "slack-api-spike/certs/localhost-key.pem")),
    }, proxyRequest);
    server.on("upgrade", proxyUpgrade);
    server.on("error", () => { console.error("Local HTTPS gateway failed to listen."); process.exitCode = 1; });
    server.listen(5174, "127.0.0.1", () => console.log("TaskFlow local HTTPS ready: https://localhost:5174"));
  } catch {
    console.error("Local HTTPS gateway could not load its certificate and key. Check TASKFLOW_HTTPS_CERT and TASKFLOW_HTTPS_KEY.");
    process.exitCode = 1;
  }
}
