# 期号 Markdown 格式规范与编辑指南

## 1. 存放与输出结构

- `md/<YYYY-MM-DD>/issue.md` + `md/<YYYY-MM-DD>/images/`
- `epub/myweekly-<YYYY-MM-DD>.epub`
- `pdf/myweekly-<YYYY-MM-DD>.pdf`

## 2. 可点击跳转语法（用于「本周热闻 Top 10」）

构建器支持在 Markdown 标题末尾写 `{#anchor-id}`，在 **EPUB 3 (KOReader)** 和 **PDF** 中均可点击跳转：

```markdown
### 本周热闻 Top 10 标题清单 {#top10-list}

1. [第一条热闻标题](#top-1)
2. [第二条热闻标题](#top-2)

---

### 1. 第一条热闻标题 {#top-1}

详情正文……

[↑ 返回 Top 10 目录](#top10-list)
```

## 3. 栏目 ID 对照

| ID | 栏目名称 |
| --- | --- |
| `news` | 信息新闻（AI 前沿动态 + 有趣数码产品新闻） |
| `top10` | 本周热闻 Top 10（先列标题，点击看详情） |
| `indie` | 独立开发 |
| `github` | GitHub 流行趋势 |
| `apps` | 有趣软件与游戏 |
| `reading` | 长文精选 |

## 4. 图文并茂规范

- 每个栏目建议至少配 1 张高对比度、浅底黑白灰阶的插图或信息图，存入 `md/<YYYY-Www>/images/`。
- 用 `![图注说明](images/xxx.png)` 引用，构建器自动打包进 EPUB 和 PDF 并渲染图注。
- 所有外文资料必须翻译为自然流畅的简体中文；多源重复资讯必须去重合并。
