import { env } from "cloudflare:workers";

export const dynamic = "force-dynamic";

const OBJECT_KEY = "xjtu-general-courses/latest.json";
const MAX_BODY_BYTES = 6_000_000;
const encoder = new TextEncoder();

function response(payload: unknown, status = 200, headers: HeadersInit = {}) {
  return Response.json(payload, {
    status,
    headers: { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", ...headers },
  });
}

function runtime() {
  const bucket = env.BUCKET;
  if (!bucket) throw new Error("course_snapshot_storage_unavailable");
  return { bucket, secret: env.SYNC_UPLOAD_SECRET ?? "" };
}

function validPayload(raw: unknown): raw is {
  format: string;
  version: number;
  source: string;
  complete: boolean;
  scope: string;
  capturedAt: string;
  total: number;
  courses: unknown[];
} {
  if (!raw || typeof raw !== "object") return false;
  const value = raw as Record<string, unknown>;
  if (
    value.format !== "xjtu-general-sync" || value.version !== 1 ||
    value.source !== "https://xkfw.xjtu.edu.cn" || value.complete !== true ||
    typeof value.scope !== "string" || value.scope.length < 5 || value.scope.length > 300 ||
    typeof value.capturedAt !== "string" || !Number.isFinite(Date.parse(value.capturedAt)) ||
    !Number.isInteger(value.total) || !Array.isArray(value.courses) ||
    value.courses.length < 1 || value.courses.length > 5000 || value.total !== value.courses.length
  ) return false;
  const ids = new Set<string>();
  for (const item of value.courses) {
    if (!item || typeof item !== "object") return false;
    const row = item as Record<string, unknown>;
    if (
      typeof row.id !== "string" || !/^[A-Z]+\d+\[\d+\]$/.test(row.id) || ids.has(row.id) ||
      typeof row.code !== "string" || !/^[A-Z]+\d+$/.test(row.code) ||
      typeof row.name !== "string" || row.name.length < 1 || row.name.length > 500 ||
      !Number.isFinite(row.credits) || !Number.isInteger(row.capacity) ||
      !Array.isArray(row.scheduleText) || !["core", "elective"].includes(String(row.type))
    ) return false;
    ids.add(row.id);
  }
  return true;
}

function hexBytes(value: string) {
  if (!/^[a-f0-9]{64}$/i.test(value)) return null;
  return Uint8Array.from(value.match(/../g)!, part => Number.parseInt(part, 16));
}

async function signed(secret: string, timestamp: string, body: string, signature: string) {
  const provided = hexBytes(signature);
  const seconds = Number(timestamp);
  if (!secret || !provided || !Number.isFinite(seconds) || Math.abs(Date.now() / 1000 - seconds) > 300) return false;
  const key = await crypto.subtle.importKey(
    "raw", encoder.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["verify"],
  );
  return crypto.subtle.verify("HMAC", key, provided, encoder.encode(`${timestamp}.${body}`));
}

export async function GET() {
  try {
    const { bucket } = runtime();
    const object = await bucket.get(OBJECT_KEY);
    if (!object) return response({ error: "snapshot_not_ready" }, 404);
    const headers = new Headers({
      "Cache-Control": "no-store",
      "Content-Type": object.httpMetadata?.contentType || "application/json; charset=utf-8",
      "X-Content-Type-Options": "nosniff",
      "X-Catalog-Captured-At": object.customMetadata?.capturedAt || "",
      "X-Catalog-Classes": object.customMetadata?.total || "",
    });
    if (object.httpEtag) headers.set("ETag", object.httpEtag);
    return new Response(object.body, { headers });
  } catch {
    return response({ error: "snapshot_unavailable" }, 503);
  }
}

export async function POST(request: Request) {
  try {
    const length = Number(request.headers.get("content-length") || "0");
    if (length > MAX_BODY_BYTES) return response({ error: "payload_too_large" }, 413);
    const body = await request.text();
    if (!body || encoder.encode(body).byteLength > MAX_BODY_BYTES) return response({ error: "payload_too_large" }, 413);
    const { bucket, secret } = runtime();
    const timestamp = request.headers.get("x-sync-timestamp") || "";
    const signature = request.headers.get("x-sync-signature") || "";
    if (!(await signed(secret, timestamp, body, signature))) return response({ error: "invalid_signature" }, 401);
    const payload: unknown = JSON.parse(body);
    if (!validPayload(payload)) return response({ error: "invalid_course_snapshot" }, 400);
    const previous = await bucket.head(OBJECT_KEY);
    if (previous?.customMetadata?.capturedAt && Date.parse(previous.customMetadata.capturedAt) > Date.parse(payload.capturedAt)) {
      return response({ error: "older_snapshot" }, 409);
    }
    await bucket.put(OBJECT_KEY, body, {
      httpMetadata: { contentType: "application/json; charset=utf-8" },
      customMetadata: { capturedAt: payload.capturedAt, total: String(payload.total), scope: payload.scope.slice(0, 300) },
    });
    return response({ published: true, capturedAt: payload.capturedAt, total: payload.total });
  } catch (error) {
    if (error instanceof SyntaxError) return response({ error: "invalid_json" }, 400);
    return response({ error: "snapshot_publish_failed" }, 503);
  }
}
