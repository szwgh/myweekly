# AGENTS.md — 《闲阅周刊》（MyWeekly）跨 Agent 协作指南

本文件面向任何 AI 编码/写作 Agent（Antigravity、Claude Code、Codex、Grok Build/Cursor、Gemini CLI 等）。接手本仓库生成新一期《闲阅周刊》或维护构建脚本时，请严格遵循以下约定。

## 项目目标

- **刊名**：《闲阅周刊》（MyWeekly）
- **定位**：面向墨水屏与平板阅读器的通用开源每周电子杂志（**正文、封面、目录中不要提及任何个人具体阅读器品牌**）。
- **输出**：每次出刊同步生成 **3 个格式**，分别存放在根目录的 3 个文件夹中：
  - `md/<YYYY-MM-DD>/issue.md` 与 `md/<YYYY-MM-DD>/images/`（按日期独立隔离，支持每周或隔几天出刊）
  - `epub/myweekly-<YYYY-MM-DD>.epub`（标准 EPUB 3，默认紧凑小字号）
  - `pdf/myweekly-<YYYY-MM-DD>.pdf`（`158×210mm` 3:4 比例杂志 PDF）

## 关键文件

- 全局配置：`config.yaml`
- 空白模板：`templates/issue-template.md`
- 排版样式：`templates/epub.css`、`templates/pdf.css`
- 一键构建：`scripts/build_issue.py`（内部调用 `scripts/build_epub.py` 与 `scripts/validate_epub.py`）
- Antigravity Skill：`.agents/skills/weekly-magazine/SKILL.md` 及 `references/issue-format.md`

## 固定 6 大栏目

1. `news` — **信息新闻**：Reddit、X、微博等渠道的 AI 前沿动态与新奇数码产品新闻
2. `top10` — **本周热闻 Top 10**：全网热度最高的 10 条资讯（每条标题使用 `### 1. 标题 {#top-1}` 锚点，自动进入前置可点击总目录）
3. `indie` — **独立开发**：独立开发者故事、新产品发布与商业化观察
4. `github` — **GitHub 流行趋势**：本周 Trending 热门开源项目表格 + 小体积卡片图
5. `apps` — **有趣软件与游戏**：实用软件、效率工具与独立游戏 + 小体积预览图
6. `reading` — **长文精选**：仅收录**明确允许转载 / 开放许可**（如 `CC BY 4.0`）的优质长文**全文**

## 编辑与排版红线

1. **版权合规（最高优先级）**：
   - 收录**全文**前必须核实其开放许可协议（如 `EFF Deeplinks` 为 `CC BY 4.0`、`Our World in Data` 为 `CC BY` 等）。
   - 未声明允许转载的受版权保护文章**绝不搬运全文**，仅做客观摘要 + 外链推荐。
   - 每篇转载/引用均须注明**原作者、原文链接与许可协议**。
2. **去重与翻译**：
   - 多源（Reddit / X / 微博 / 媒体）出现的相同或类似事件必须**去重合并**，标注综合来源。
   - 所有外文资料自动翻译为自然流畅的简体中文。
3. **图文并茂且体积克制**：
   - 尽量为软件、游戏、GitHub 等栏目配图，但控制体积与清晰度（`config.yaml` 默认 `image_max_width: 760`）。
   - 每期配图仅放在 `md/<YYYY-MM-DD>/images/` 下，相对路径引用。
4. **阅读体验约定**：
   - 封面后紧接即为**可点击总目录**（自动包含全栏目、文章和 `### ... {#id}` 子标题），之后顺序翻页即可。
   - 每个栏目大标题及后续文章顶部自动带 **`← 返回目录`** 链接。
   - **不要生成多余的封底版权/编译日期页（colophon）**。

## 常用命令

```bash
# 一键生成并校验 MD + EPUB 3 + PDF
python3 scripts/build_issue.py md/<YYYY-MM-DD>

# 仅校验 EPUB 3
python3 scripts/validate_epub.py epub/myweekly-<YYYY-MM-DD>.epub
```

## 开放许可长文白名单（多源自动轮换）

- **Our World in Data**（`https://ourworldindata.org/atom.xml`）：`CC BY 4.0`
- **Mozilla Hacks**（`https://hacks.mozilla.org/feed/`）：`CC BY-SA 3.0`
- **Wikimedia Diff**（`https://diff.wikimedia.org/feed/`）：`CC BY-SA 4.0`
- **Creative Commons Blog**（`https://creativecommons.org/feed/`）：`CC BY 4.0`
- **EFF Deeplinks**（`https://www.eff.org/rss/updates.xml`）：`CC BY 4.0`（支持 `.md` 原文端点）
- *（注意：跳过 `CC BY-ND` 禁止演绎/翻译的来源；其他明确声明 `CC BY` / `CC BY-SA` / 公有领域 / MIT 的文章均可收录）*

## 发布流程（每周五 09:00 定时出刊）

1. **80% 自动收集 + 20% 个人私藏**：先检查本地 `inbox/` 目录（已 `.gitignore`），优先纳入用户随手丢进来的链接或笔记。
2. 新建 `md/<YYYY-MM-DD>/images/` 并撰写 `md/<YYYY-MM-DD>/issue.md`（递增 `issue` 编号）。
3. 运行 `python3 scripts/build_issue.py md/<YYYY-MM-DD>`，会自动生成并校验 `epub/` 与 `pdf/`，同时更新 **`README.md` 目录表、`docs/opds.xml`（KOReader OPDS 订阅源）与 `docs/index.html`**。
4. 提交并推送至 GitHub：

```bash
git add .
git commit -m "chore(issue): publish <YYYY-MM-DD>"
git push
```
