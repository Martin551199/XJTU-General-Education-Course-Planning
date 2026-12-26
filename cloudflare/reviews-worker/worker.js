/**
 * Cloudflare Worker relay for zero-login course review submissions.
 *
 * Keeps the fine-grained GitHub Token strictly on Cloudflare's edge (env.GITHUB_TOKEN),
 * validates payloads, applies basic rate limiting, and creates a `course-review` GitHub Issue
 * which is then merged automatically into `public/data/community-reviews.json` by GitHub Actions.
 */

const REPO = "Martin551199/XJTU-General-Education-Course-Planning";
const RATINGS = { "强推": 5, "推荐": 4, "一般": 3, "避雷": 2, "强避雷": 1 };
const CODE_RE = /^[A-Z]+\d+$/;

// Best-effort in-isolate rate limiting (pair with Cloudflare WAF Rate Limiting Rules in production).
const rateBucket = new Map();
const WINDOW_MS = 60 * 60 * 1000;
const MAX_PER_WINDOW = 10;

function json(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "POST, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
    },
  });
}

function checkRateLimit(ip) {
  const now = Date.now();
  const timestamps = (rateBucket.get(ip) || []).filter((ts) => now - ts < WINDOW_MS);
  if (timestamps.length >= MAX_PER_WINDOW) {
    return false;
  }
  timestamps.push(now);
  rateBucket.set(ip, timestamps);
  return true;
}

function sanitize(raw) {
  if (!raw || typeof raw !== "object") {
    throw new Error("请求数据格式无效");
  }
  const name = String(raw.name || "").trim().slice(0, 120);
  if (!name) throw new Error("请填写课程名称");
  const rating = String(raw.rating || "").trim();
  if (!(rating in RATINGS)) throw new Error("推荐等级无效");
  const comment = String(raw.comment || "").trim().slice(0, 2000);
  if (!comment) throw new Error("请填写评价内容");
  const codeRaw = String(raw.code || "").trim().toUpperCase().slice(0, 40);
  const code = CODE_RE.test(codeRaw) ? codeRaw : "";
  const teacher = String(raw.teacher || "").trim().slice(0, 80);
  const term = String(raw.term || "").trim().slice(0, 40);
  const id = String(raw.id || "").trim().slice(0, 80) || `rev-${crypto.randomUUID().slice(0, 12)}`;
  const createdAt = new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
  return {
    id,
    code,
    name,
    teacher,
    term,
    rating,
    value: RATINGS[rating],
    comment,
    createdAt,
  };
}

function buildIssueBody(entry) {
  return [
    "### 通识课评价反馈（来自应用内直交）",
    "",
    `- **课程名称**：${entry.name}`,
    `- **课程号**：${entry.code || "未填写"}`,
    `- **授课教师**：${entry.teacher || "未填写"}`,
    `- **修读学期**：${entry.term || "未填写"}`,
    `- **推荐等级**：${entry.rating}（${entry.value}/5）`,
    "",
    "### 详细评价",
    entry.comment,
    "",
    "```json xjtu-review",
    JSON.stringify(entry, null, 2),
    "```",
  ].join("\n");
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return json({ ok: true }, 204);
    }
    if (request.method !== "POST") {
      return json({ ok: false, error: "仅支持 POST 提交" }, 405);
    }
    if (!env.GITHUB_TOKEN) {
      return json({ ok: false, error: "服务端未配置 GITHUB_TOKEN" }, 503);
    }
    const ip = request.headers.get("CF-Connecting-IP") || "unknown";
    if (!checkRateLimit(ip)) {
      return json({ ok: false, error: "提交过于频繁，请稍后再试" }, 429);
    }

    let entry;
    try {
      const text = await request.text();
      if (text.length > 16384) {
        return json({ ok: false, error: "提交内容过大" }, 413);
      }
      entry = sanitize(JSON.parse(text));
    } catch (err) {
      return json({ ok: false, error: err.message || "提交内容无效" }, 400);
    }

    const repo = env.GITHUB_REPO || REPO;
    const ghResp = await fetch(`https://api.github.com/repos/${repo}/issues`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GITHUB_TOKEN}`,
        Accept: "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "XJTUCoursePlanner-ReviewRelay/1.0",
        "X-GitHub-Api-Version": "2022-11-28",
      },
      body: JSON.stringify({
        title: `[课程评价] ${entry.name} · ${entry.rating}`,
        labels: ["course-review"],
        body: buildIssueBody(entry),
      }),
    });

    if (!ghResp.ok) {
      return json({ ok: false, error: `GitHub 写入失败（${ghResp.status}）` }, 502);
    }
    const created = await ghResp.json();
    return json({
      ok: true,
      id: entry.id,
      issueNumber: created.number,
      issueUrl: created.html_url,
    });
  },
};
