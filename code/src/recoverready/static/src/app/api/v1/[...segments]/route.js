import { request as httpRequest } from "node:http";
import { request as httpsRequest } from "node:https";
import { Readable } from "node:stream";

export const runtime = "nodejs";
const hopHeaders = new Set([
  "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
  "te", "trailer", "transfer-encoding", "upgrade",
]);

async function forward(request) {
  const incoming = new URL(request.url);
  const base = process.env.RECOVERREADY_API_UPSTREAM || "http://127.0.0.1:8080";
  const upstream = new URL(base);
  upstream.pathname = incoming.pathname;
  upstream.search = incoming.search;
  const headers = Object.fromEntries([...request.headers].filter(([name]) => !hopHeaders.has(name)));
  // FastAPI compares Origin with Host for writes. Keep the browser's original pair.
  headers.host = request.headers.get("host") || incoming.host;
  const transport = upstream.protocol === "https:" ? httpsRequest : httpRequest;
  return new Promise(resolve => {
    const proxy = transport(upstream, { method: request.method, headers, signal: request.signal }, response => {
      const forwarded = new Headers();
      for (const [name, value] of Object.entries(response.headers)) {
        if (value !== undefined && !hopHeaders.has(name)) {
          for (const part of [].concat(value)) forwarded.append(name, part);
        }
      }
      resolve(new Response(Readable.toWeb(response), { status: response.statusCode, headers: forwarded }));
    });
    proxy.on("error", () => resolve(Response.json(
      { message: "Could not connect to the simulator. Check the connection and try again." }, { status: 502 },
    )));
    if (request.method === "POST" && request.body) {
      const body = Readable.fromWeb(request.body);
      body.on("error", error => proxy.destroy(error));
      body.pipe(proxy);
    } else {
      proxy.end();
    }
  });
}

export { forward as GET, forward as POST };
