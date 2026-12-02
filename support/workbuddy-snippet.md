<!-- LLM-KB-KIT:BEGIN -->
## 知识库启动指针（LLM KB Kit）

每次会话第一件事：读 `<KB_ROOT>\index.md`；操作规则在 `<KB_ROOT>\AGENTS.md`。
- 产出分两档：`产出\`（会迭代）/ `杂活\`（一次性）。
- 写库前看 `log.md` 末尾有没有未释放的 claim；有就只读。
- `raw\` 只追加；`_source\`、`_backup\` 只读。
- 改项目用 `claim.py` 抢锁，进度看项目根 `_状态.md`；新建项目做四件事。
- 收尾：`<PYTHON> "<KB_ROOT>\_tools\kb.py" all`。
读不到文件就停手说明，不要凭记忆瞎干。
<!-- LLM-KB-KIT:END -->
