# 知识库全局规则（LLM KB Kit）

> 本文件由安装器写入 `~/.trae-cn/user_rules/kb-guard.md`。工作区不在库内时，靠它把 agent 指回知识库。
> 规则唯一源头：`<KB_ROOT>\AGENTS.md`。

## 库在哪

`<KB_ROOT>`

## 开场必读

1. `<KB_ROOT>\AGENTS.md`（操作规则）
2. `<KB_ROOT>\index.md`（总目录）
3. 写页 / 改结构时：`<KB_ROOT>\wiki\knowledge\页面契约.md`

读不到就停手并说明，不要凭记忆瞎干。

## 写入协议

- 写 `wiki\` / `index.md` / `log.md` / `AGENTS.md` 前，先看 `<KB_ROOT>\log.md` 末尾有没有只 `claim` 未 `done` 的条目；有就只读不写。
- 没有就追加 `## [YYYY-MM-DD] claim | trae`，干完追加 `done`，再跑收尾。
- 改项目用 `claim.py` 抢锁：`<PYTHON> "<KB_ROOT>\_tools\claim.py" <项目目录> --as trae`，退出码 0 才能开工；进度看项目根 `_状态.md`。
- 新建项目要做四件事：`git init` + `.gitignore`、项目根 `AGENTS.md`、`_状态.md`、`wiki\projects\` 同名页。
- 成品分两档：会迭代的进 `产出\`，做完就完的进 `杂活\`。
- `raw\` **只追加**；`_source\`、`_backup\` 只读。

## 收尾

```
<PYTHON> "<KB_ROOT>\_tools\kb.py" all
```

判据看退出码，不看输出里有没有“通过”两个字。
