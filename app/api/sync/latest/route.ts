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

function cleanPayload(raw: unknown) {
  if (!raw || typeof raw !== "object") return false;
  const value = raw as Record<string, unknown>;
  if (
    value.format !== "xjtu-general-sync" || value.version !== 1 ||
    value.source !== "https://xkfw.xjtu.edu.cn" || value.complete !== true ||
    typeof value.scope !== "string" || value.scope.length < 5 || value.scope.length > 160 ||
    typeof value.startedAt !== "string" || !Number.isFinite(Date.parse(value.startedAt)) ||
    typeof value.capturedAt !== "string" || !Number.isFinite(Date.parse(value.capturedAt)) ||
    Date.parse(value.capturedAt) < Date.parse(value.startedAt) ||
    !Number.isInteger(value.pages) || Number(value.pages) < 1 || Number(value.pages) > 1000 ||
    !Number.isInteger(value.total) || !Array.isArray(value.courses) ||
    value.courses.length < 1 || value.courses.length > 5000 || value.total !== value.courses.length
  ) return false;
  const ids = new Set<string>();
  const courses: Record<string, unknown>[] = [];
  for (const item of value.courses) {
    if (!item || typeof item !== "object") return false;
    const row = item as Record<string, unknown>;
    if (
      typeof row.id !== "string" || !/^[A-Z]+\d+\[\d+\]$/.test(row.id) || ids.has(row.id) ||
      typeof row.code !== "string" || !/^[A-Z]+\d+$/.test(row.code) ||
      typeof row.name !== "string" || row.name.length < 1 || row.name.length > 500 ||
      row.id.split("[")[0] !== row.code ||
      typeof row.teachers !== "string" || row.teachers.length > 1000 ||
      typeof row.module !== "string" || row.module.length > 100 ||
      !Number.isFinite(row.credits) || Number(row.credits) <= 0 || Number(row.credits) > 30 ||
      !Number.isInteger(row.capacity) || Number(row.capacity) < 0 || Number(row.capacity) > 100000 ||
      !(row.enrolled === null || (Number.isInteger(row.enrolled) && Number(row.enrolled) >= 0 && Number(row.enrolled) <= 100000)) ||
      typeof row.full !== "boolean" || !Array.isArray(row.scheduleText) || row.scheduleText.length > 100 ||
      row.scheduleText.some(text => typeof text !== "string" || text.length > 1000) ||
      !Array.isArray(row.remarks) || row.remarks.length > 50 || row.remarks.some(text => typeof text !== "string" || text.length > 2000) ||
      !["core", "elective"].includes(String(row.type)) ||
      !Number.isInteger(row.sourcePage) || Number(row.sourcePage) < 1 || Number(row.sourcePage) > Number(value.pages)
    ) return false;
    ids.add(row.id);
    const shortText = (field: string, max: number) => typeof row[field] === "string" && row[field].length <= max ? row[field] : "";
    courses.push({
      id: row.id, code: row.code, name: row.name, teachers: row.teachers,
      type: row.type, module: row.module, credits: row.credits, capacity: row.capacity,
      enrolled: row.enrolled, full: row.full, scheduleText: row.scheduleText, remarks: row.remarks,
      hours: shortText("hours", 80), department: shortText("department", 200),
      exam: shortText("exam", 200), detailText: shortText("detailText", 60000),
      detailFresh: row.detailFresh === true, sourcePage: row.sourcePage,
    });
  }
  return {
    format: "xjtu-general-sync", version: 1, source: "https://xkfw.xjtu.edu.cn", complete: true,
    scope: value.scope, startedAt: value.startedAt, capturedAt: value.capturedAt,
    pages: value.pages, total: courses.length, courses,
  };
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
    const payload = cleanPayload(JSON.parse(body));
    if (!payload) return response({ error: "invalid_course_snapshot" }, 400);
    const previous = await bucket.head(OBJECT_KEY);
    if (previous?.customMetadata?.capturedAt && Date.parse(previous.customMetadata.capturedAt) > Date.parse(payload.capturedAt)) {
      return response({ error: "older_snapshot" }, 409);
    }
    const cleanBody = JSON.stringify(payload);
    await bucket.put(OBJECT_KEY, cleanBody, {
      httpMetadata: { contentType: "application/json; charset=utf-8" },
      customMetadata: { capturedAt: payload.capturedAt, total: String(payload.total), scope: payload.scope.slice(0, 300) },
    });
    return response({ published: true, capturedAt: payload.capturedAt, total: payload.total });
  } catch (error) {
    if (error instanceof SyntaxError) return response({ error: "invalid_json" }, 400);
    return response({ error: "snapshot_publish_failed" }, 503);
  }
}
