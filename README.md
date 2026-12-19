# Signal Desk · 一手英文高维简报工具

专为**不想被单一平台或模型绑定**的中文读者打造的零依赖信息系统：拉取 **42 个一手英文源**，重点强化**独立开发者变现拆解**与**宏观利率/经济周期**视角；技术模块过滤底层代码细节，商业/财富/人文模块保留真实数字、案例与推导细节。按**简报**与**长文**两层输出高保真中文阅读网页，支持 5.0 满分（0.5 步长）纯矢量星级评分与行内黑话悬停注释。

## 目录结构（核心资产完全纯文本化）

- `feeds.json`：42 个已实测可用的英文一手信源
  - `ai_engineering`（9 源）：AI 能力演进、高维工程与 Agent 范式
  - `indie_business`（13 源）：重点覆盖独立开发者变现拆解、定价策略与一人公司实战
  - `macro_wealth`（14 源）：重点覆盖央行利率、美债收益率、通胀/流动性/信贷周期与财富认知
  - `humanities`（6 源）：哲学、历史、心理、文化与前沿科学长文
- `feeds.opml`：自动导出的标准 OPML 2.0 文件，可随时导入 Folo、Readwise Reader、NetNewsWire 等阅读器
- `prompt.md`：可移植的中文总编筛选、评分与翻译规则（不绑任何模型）
- `scripts/`：全部使用 Python 3 标准库编写，**无需 `pip install` 任何第三方包**
  - `export_opml.py`：由 `feeds.json` 导出 `feeds.opml`
  - `fetch.py`：并发抓取一手 RSS/Atom 与 Hacker News，也支持 `--fetch-article <url>` 提取单篇长文正文
  - `summarize.py`：通用 OpenAI 兼容 API 精编器（支持跨日 URL 去重、`LLM_MAX_TOKENS=8192` 防截断、JSON 降级重试与输出校验）
  - `build_site.py`：把所有 `data/digests/*.json` 打包为可离线/手机直开的静态网页 `site/index.html`（含 `site/.nojekyll`）
- `data/raw/YYYY-MM-DD.json`：每日抓取的原始一手素材快照
- `data/digests/YYYY-MM-DD.json`：每日精编后的双层中文简报数据
- `site/index.html`：独立阅读器网页（浅色/深色主题、已读进度、评分星标、分栏区分简报与长文、悬停行话注释、可折叠目录抽屉）

---

## 推荐部署：GitHub Pages 免费托管 + 每日云端自动更新

> **注意**：免费 GitHub 账号使用 GitHub Pages 需要将仓库设为 **Public（公开）**；你的模型 API Key 存放在加密的 GitHub Secrets 中，不会出现在代码里。

### 第 1 步：新建空仓库
在 GitHub 创建一个名为 `signal-desk` 的空仓库（选择 **Public**，不要勾选 Initialize with README/.gitignore）。

### 第 2 步：推送本地代码
```bash
cd /Users/bytedance/.gemini/antigravity/scratch/signal-desk
git remote add origin https://github.com/<你的用户名>/signal-desk.git
git push -u origin main
```

### 第 3 步：开启 GitHub Pages（立即可看第 1 期）
进入仓库 `Settings → Pages`，将 **Source** 设为 **GitHub Actions**。`deploy-pages.yml` 工作流无需任何 API Key 即可把已有简报发布到：
`https://<你的用户名>.github.io/signal-desk/`（手机打开后点击「添加到主屏幕」即可像 App 一样使用）。

### 第 4 步：配置模型 Secret 开启每日 07:30 自动更新
进入仓库 `Settings → Secrets and variables → Actions → New repository secret`，添加以下 3 项：
- `LLM_BASE_URL`
- `LLM_API_KEY`
- `LLM_MODEL`

常见预设参考：
- **Gemini（Google AI Studio 免费申请 Key，不绑卡）**：`https://generativelanguage.googleapis.com/v1beta/openai` / `gemini-2.5-flash`
- **DeepSeek（高性价比中文编译）**：`https://api.deepseek.com/v1` / `deepseek-chat`
- **OpenRouter（一个 Key 随切模型）**：`https://openrouter.ai/api/v1` / `anthropic/claude-sonnet-4.5`
- **xAI Grok**：`https://api.x.ai/v1` / `grok-4.7`

（可选）在 `Variables` 中新增 `LLM_MAX_TOKENS`（默认已为 `8192`）。

配置完成后，进入 `Actions → Daily Signal Desk Digest → Run workflow` 手动触发一次验证；此后每天北京时间 **07:30** 会自动抓取、精编、提交快照并更新网页。

---

## 其他使用方式

### 方式 A：本地零成本对话模式
在任意 AI Agent 里说：
> “按 `prompt.md` 的规则，运行 `scripts/fetch.py` 抓取今天的一手英文源，必要时用 `--fetch-article` 读全文，生成 `data/digests/YYYY-MM-DD.json` 并运行 `scripts/build_site.py`。”

### 方式 B：本地命令行运行 API 精编
```bash
cp .env.example .env
# 编辑 .env，填入 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL
TODAY=$(date +%Y-%m-%d)
python3 scripts/fetch.py --date "$TODAY" --days 14 --limit-per-feed 5
python3 scripts/summarize.py --date "$TODAY" --dry-run
python3 scripts/summarize.py --date "$TODAY"
python3 scripts/build_site.py
```

### 方式 C：导入通用 RSS 阅读器
把 `feeds.opml`（或网页右上角下载按钮获取的文件）导入 **Folo**、**Readwise Reader** 或 **NetNewsWire**。
