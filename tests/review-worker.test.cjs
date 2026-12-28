const assert = require("node:assert/strict");
const test = require("node:test");

async function handle(request, allowed = true) {
  const { default: relay } = await import("../cloudflare/reviews-worker/worker.js");
  return relay.fetch(request, {
    GITHUB_TOKEN: "test-only",
    REVIEW_LIMITER: { limit: async () => ({success: allowed}) },
  });
}

const url = "https://example.invalid/";
const post = (body) => new Request(url, {method: "POST", body});

test("preflight responds with a bodyless 204", async () => {
  const result = await handle(new Request(url, {method: "OPTIONS"}));
  assert.equal(result.status, 204);
  assert.equal(result.body, null);
  assert.match(result.headers.get("Access-Control-Allow-Methods"), /POST/);
});

test("relay enforces the byte limit, shared limiter and literal rating labels", async () => {
  assert.equal((await handle(post("测".repeat(6000)))).status, 413);
  assert.equal((await handle(post("{}"), false)).status, 429);
  assert.equal((await handle(post(JSON.stringify({
    name:"测试课程",rating:"constructor",comment:"测试内容"
  })))).status, 400);
});

test("the server assigns the review id from the created issue", async t => {
  t.mock.method(globalThis,"fetch",async (_url,opts) => {
    const payload=JSON.parse(opts.body);
    assert.equal(payload.body.includes("client-chosen"),false);
    return Response.json({number:765, html_url:url});
  });
  const result = await handle(post(JSON.stringify({
    name:"课程",rating:"强避雷",comment:"示例评价",id:"client-chosen"
  })));
  assert.equal((await result.json()).id,"issue-765");
});
