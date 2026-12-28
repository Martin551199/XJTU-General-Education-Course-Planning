# 通识课评价免登录直交中转（Cloudflare Worker）

桌面客户端无法内置 GitHub Token（公开分发会导致密钥泄露并被自动吊销）。部署本极简 Worker 后，同学在应用内填写评分和评价点「确认提交」即可**免 GitHub 账号一键写入仓库**，并由 `.github/workflows/sync-reviews.yml` 自动合并到 `public/data/community-reviews.json`，全员下次打开应用自动同步。

## 2 分钟部署步骤

1. 在 GitHub 生成一个 **Fine-grained Personal Access Token**：
   - Repository access：仅选 `Martin551199/XJTU-General-Education-Course-Planning`
   - Repository permissions：**Issues → Read and write**（其余权限全设为 No access）
2. 在本目录执行：
   ```powershell
   npx wrangler login
   npx wrangler secret put GITHUB_TOKEN
   npx wrangler deploy
   ```
3. 记下输出的 Worker 地址（例如 `https://xjtu-course-reviews-relay.<你的子域>.workers.dev`），填入 `desktop/reviews.py` 的 `REVIEW_SUBMIT_ENDPOINT`后重新打包，或在运行客户端时设置 `XJTU_REVIEW_ENDPOINT`。只使用自己信任的 HTTPS 中转地址。
4. 仓库的 wrangler.toml 已配置 REVIEW_LIMITER。同一 Cloudflare 节点对每个来源 IP 每分钟允许 5 次请求。部署前确认 namespace_id 在账号内独立。没有绑定时中转拒绝提交。该限流按节点生效，并非严格的全局计数。可按需在 WAF 补充更长时段规则。
5. 请求正文上限为 16 KiB。成功响应表示 GitHub Issue 已创建。通过校验后才会收录到公共数据文件，编辑已收录内容需仓库所有者添加 review-approved 标签重新审核。
