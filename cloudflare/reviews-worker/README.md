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
3. 记下输出的 Worker 地址（例如 `https://xjtu-course-reviews-relay.<你的子域>.workers.dev`），填入 `desktop/reviews.py` 的 `REVIEW_SUBMIT_ENDPOINT`（或打包前设环境变量 `XJTU_REVIEW_ENDPOINT`）后重新打包即可启用一键直交。
4. 建议在 Cloudflare 控制台为该 Worker 补一条免费 WAF Rate Limiting 规则（例如单 IP 每 10 分钟最多 5 次 POST）防灌水。
