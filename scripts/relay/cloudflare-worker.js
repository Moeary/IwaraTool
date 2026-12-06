// IwaraTool relay for the WebAssembly page, as a Cloudflare Worker (free plan is enough).
//
// The Iwara API and image host answer cross-origin requests only from https://www.iwara.tv,
// so the page sends   <worker>/<host>/<path>?<query>   and this Worker fetches
// https://<host>/<path>?<query>  and answers with CORS headers for the page.
// Same protocol as the Docker server's /relay (app/server/media.py).
//
// Deploy: Workers & Pages → Create → Worker → paste this file → Deploy, then
//   Settings → Variables and Secrets → add a Secret  RELAY_KEY  (any long random text);
//   optional variable  ALLOWED_ORIGINS  = https://your-page.example (comma separated; any when unset).
// In the page enter  https://<name>.<account>.workers.dev  and the key.
//
// If Iwara answers the Worker with 403 (Cloudflare checks), use the Docker server's relay instead.

const HOST_SUFFIXES = [".iwara.tv", ".iwara.ai", "oreno3d.com"];
const REQUEST_HEADERS = ["authorization", "x-version", "x-site", "content-type", "range", "accept-language"];
const RESPONSE_HEADERS = ["content-type", "content-range", "accept-ranges", "content-length", "cache-control",
  "last-modified", "etag"];
const ALLOW_HEADERS = "authorization, x-version, x-site, content-type, accept, range, x-relay-key";
const KEY_PARAM = "relay_key";
const API_ACCEPT = "application/json, text/plain, */*";

function hostAllowed(host) {
  host = host.toLowerCase();
  return HOST_SUFFIXES.some((suffix) => host === suffix.replace(/^\./, "") || host.endsWith(suffix));
}

function corsHeaders(request, env) {
  const origin = request.headers.get("Origin");
  if (!origin) return {};
  const allowed = (env.ALLOWED_ORIGINS || "").split(",").map((o) => o.trim().replace(/\/$/, "")).filter(Boolean);
  if (allowed.length && !allowed.includes(origin.replace(/\/$/, ""))) return {};
  return {
    "Access-Control-Allow-Origin": origin,
    "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
    "Access-Control-Allow-Headers": ALLOW_HEADERS,
    "Access-Control-Expose-Headers": RESPONSE_HEADERS.join(", "),
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin",
  };
}

function sameKey(a, b) {
  if (!a || !b || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

export default {
  async fetch(request, env) {
    const cors = corsHeaders(request, env);
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: cors });
    const url = new URL(request.url);
    const given = request.headers.get("X-Relay-Key") || url.searchParams.get(KEY_PARAM) || "";
    if (!env.RELAY_KEY || !sameKey(given, env.RELAY_KEY)) {
      return new Response("Relay key required", { status: 401, headers: cors });
    }
    const [, host, ...rest] = url.pathname.split("/");
    if (!host || !hostAllowed(host)) return new Response("Host not allowed", { status: 403, headers: cors });
    url.searchParams.delete(KEY_PARAM);
    const target = `https://${host}/${rest.join("/")}${url.searchParams.toString() ? "?" + url.searchParams : ""}`;

    const site = (request.headers.get("X-Site") || "www.iwara.tv").toLowerCase();
    const origin = hostAllowed(site) ? `https://${site}` : "https://www.iwara.tv";
    const headers = new Headers({
      Origin: origin,
      Referer: origin + "/",
      Accept: host.startsWith("api") ? API_ACCEPT : "*/*",
      "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    });
    for (const name of REQUEST_HEADERS) {
      const value = request.headers.get(name);
      if (value) headers.set(name, value);
    }
    const body = ["GET", "HEAD"].includes(request.method) ? undefined : await request.arrayBuffer();
    let upstream;
    try {
      upstream = await fetch(target, { method: request.method, headers, body, redirect: "follow" });
    } catch (error) {
      return new Response("Upstream failed", { status: 502, headers: cors });
    }
    const out = new Headers(cors);
    for (const name of RESPONSE_HEADERS) {
      const value = upstream.headers.get(name);
      if (value) out.set(name, value);
    }
    return new Response(upstream.body, { status: upstream.status, headers: out });
  },
};
