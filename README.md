# 闲阅周刊（MyWeekly）

专为**墨水屏与平板阅读器（兼容 KOReader 等主流 EPUB/PDF 阅读器）**优化的开源每周电子杂志生成工具。

一次整理为 **Markdown**，一键同步输出 **MD / EPUB 3 / PDF** 三种格式，分别存放在根目录的 3 个文件夹中，方便个人阅读与开源分享。

## 最新期次直达

<!-- ISSUES_TABLE_START -->
| 期号 | 发布日期 | 核心看点 | 在线 / 下载 |
| --- | --- | --- | --- |
| **No.004** | `2027-01-02` | 2026 年全年及 12 月汽车销量 / 交付汇总：比亚迪 460 ；CoMaps 发布 2026.12.27 – 室内地图 | [MD](md/2027-01-02/issue.md) · [EPUB](https://raw.githubusercontent.com/szwgh/myweekly/main/epub/myweekly-2027-01-02.epub) · [PDF](https://raw.githubusercontent.com/szwgh/myweekly/main/pdf/myweekly-2027-01-02.pdf) |
| **No.003** | `2027-01-01` | AI 基建需求暴涨，韩国 12 月半导体出口首破 700 亿美元同比；最后的书架：去中心化安娜档案的项目 | [MD](md/2027-01-01/issue.md) · [EPUB](https://raw.githubusercontent.com/szwgh/myweekly/main/epub/myweekly-2027-01-01.epub) · [PDF](https://raw.githubusercontent.com/szwgh/myweekly/main/pdf/myweekly-2027-01-01.pdf) |
| **No.002** | `2026-12-30` | 16GB 内存就能跑：Unsloth 量化阿里 Qwen4 AI 大；A 26-year-old glibc bug that gives | [MD](md/2026-12-30/issue.md) · [EPUB](https://raw.githubusercontent.com/szwgh/myweekly/main/epub/myweekly-2026-12-30.epub) · [PDF](https://raw.githubusercontent.com/szwgh/myweekly/main/pdf/myweekly-2026-12-30.pdf) |
| **No.001** | `2026-12-28` | AI 编程三强格局洗牌：Claude 5.6、Cursor 更名 Grok Build、Codex；中国生成式 AI 用户达 7.11 亿；Kimi K3.2 Flash 与混元 Hy4.1 Flash | [MD](md/2026-12-28/issue.md) · [EPUB](https://raw.githubusercontent.com/szwgh/myweekly/main/epub/myweekly-2026-12-28.epub) · [PDF](https://raw.githubusercontent.com/szwgh/myweekly/main/pdf/myweekly-2026-12-28.pdf) |
<!-- ISSUES_TABLE_END -->

> **KOReader / 阅读器 OPDS 订阅地址**：`https://raw.githubusercontent.com/szwgh/myweekly/main/docs/opds.xml`（启用 GitHub Pages 后也可使用 `https://szwgh.github.io/myweekly/opds.xml`）

## 三个输出目录

| 目录 | 内容 | 适用场景 |
| --- | --- | --- |
| [`md/`](md/) | 每期自包含的 Markdown 源稿与配图（图文混排） | Git 归档、在线浏览、二次编辑 |
| [`epub/`](epub/) | 标准 **EPUB 3** 电子杂志（默认偏小紧凑字号 + 可点击总目录 + 自动黑白封面） | 墨水屏 / 手机 / 平板阅读器 |
| [`pdf/`](pdf/) | `158×210mm`（3:4 电子书比例）杂志 **PDF** | 固定排版阅读、电脑 / 平板 / 打印 |

## 默认固定栏目

1. **信息新闻**：Reddit、X、微博等渠道的 AI 前沿动态与新奇数码产品新闻
2. **本周热闻 Top 10**：全网热度最高的 10 条资讯（目录直达，大标题旁可一键返回目录）
3. **独立开发**：独立开发者新产品、变现与增长案例
4. **GitHub 流行趋势**：本周 Trending 热门开源项目（附小体积卡片图）
5. **有趣软件与游戏**：新发现的实用软件、工具与独立游戏（附小体积预览图）
6. **长文精选**：仅收录明确允许转载（如 CC BY / 开放许可）的优质长文**全文**，完整注明作者、出处与许可协议

## 版权与转载原则

- 本项目仅对**明确允许转载 / 开放许可**（如 Creative Commons `CC BY`、公有领域等）的文章收录**全文**并注明原作者、原文链接与协议。
- 受版权限制的内容绝不全文搬运，仅保留客观事实摘要、点评与原始链接。
- 配图统一压缩为小体积清晰图（默认最大宽度 `760px`），兼顾可读性与离线体积。

## 快速开始

每期杂志拥有**独立的按日期命名的子目录**（支持每周或隔几天随时出刊，图片互不混杂）：

```text
md/
└── 2026-12-28/
    ├── issue.md
    └── images/          # 仅存放本期配图
epub/
└── myweekly-2026-12-28.epub
pdf/
└── myweekly-2026-12-28.pdf
```

```bash
# 一键生成 MD + EPUB 3 + PDF
python3 scripts/build_issue.py md/2026-12-28
```

## License

MIT（各期转载长文的版权归原作者及对应开放许可协议所有）
