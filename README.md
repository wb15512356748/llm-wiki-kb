# LLM Wiki 中文知识库框架

**一个能用 WorkBuddy / Trae 共同维护的本地知识库：中文页面契约 + 一键安装 + 自检工作台。**

本仓库只包含**框架**：目录结构、操作规则、页面格式、体检脚本、可视化工作台，以及 WorkBuddy / Trae 的接入配置。**不含任何个人偏好、个人项目或私有知识内容**——那些在你安装后自己长出来。

> 设计依据：Andrej Karpathy 的 [LLM Wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f) 模式——让 LLM 帮你把散落的对话、资料和判断沉淀成可检索、可维护的本地知识库。

![赛博工作台预览](docs/workbench-preview.png)

> 安装后跑一次 `kb.py all` 生成的工作台（截图取自模板默认内容：22 页，LINT OK，双客户端 LINK 2/2）。

## 它解决什么问题

- 和 AI 聊完就忘，三个月后找不到当时的结论
- 资料散在桌面、微信、浏览器收藏夹，用的时候想不起在哪
- 多个 AI 客户端各写各的，同一件事出现三个版本
- 想让 AI 维护知识库，但它“看起来做完了”，实际没写、没改、没检查

这个框架用四件事回应：**分层存放**（原文 / 结论 / 成品）、**单一入口**（`kb.py all`）、**写入协议**（claim / done）、**机器体检**（格式、死链、状态词、跨页数字）。

## 30 秒开始

1. 下载本仓库（`Code → Download ZIP`，或 `git clone`）
2. 双击 **`install.bat`**
3. 按提示选择安装目录（默认 `桌面\LLM知识库`）
4. 用 **Trae 打开安装目录**，或在 **WorkBuddy 新开一个会话**
5. 先读 `总纲.md`，再读 `上手-5分钟.md`

安装器会自动完成：

- 检测 Python 3.8+
- 复制知识库框架
- 写 Trae 项目级规则 + 用户级全局规则
- 在 WorkBuddy 的 `MEMORY.md` 里追加启动指针（检测到用户目录时）
- 创建桌面「知识库体检」「赛博工作台」快捷方式
- 初始化 git 仓库（检测到 git 时）
- 跑一次 `kb.py all`，首次体检 0 error / 0 warning

## 手动安装

```powershell
powershell -ExecutionPolicy Bypass -File install.ps1 -Target "D:\LLM知识库"
```

常用参数：

| 参数 | 作用 |
|---|---|
| `-Target "D:\LLM知识库"` | 指定安装目录 |
| `-Python "C:\...\python.exe"` | 指定解释器 |
| `-Force` | 目标目录非空时继续（只覆盖模板文件，不删已有文件） |
| `-NoShortcut` | 不创建桌面快捷方式 |
| `-NoClientConfig` | 只装知识库本体，不写 Trae 全局规则 / WorkBuddy MEMORY.md |
| `-NoGit` | 不初始化 git 仓库 |

## 目录长什么样

```
LLM知识库\
├── 总纲.md              # 一屏入口：这是什么、怎么开工、边界、五个坑
├── AGENTS.md            # 规则唯一源头：写入协议 / 收尾 / 删除归档 / 多客户端
├── index.md             # 总目录：一行一条目标线
├── log.md               # 操作日志，只追加
├── 上手-5分钟.md         # 教程：改一页 → 跑收尾
├── wiki\
│   ├── projects\        # 项目档案
│   ├── knowledge\       # 领域知识 + 页面契约
│   ├── experience\      # 铁律 + A~H 分类 + 维护机制
│   └── _索引.md         # 经验与知识全表
├── 产出\                # 会迭代的项目（不进 git）
├── 杂活\                # 做完就完的一次性任务（不进 git）
├── raw\                 # 原文 / 证据（只追加）
├── _source\ _backup\    # 只读
├── _archived\           # 下线归档（替代删除）
├── _tools\              # kb.py / 体检 / 工作台生成器
└── .trae\rules\         # Trae 项目级规则
```

## 三个模块，一个入口

```mermaid
flowchart LR
    A[wiki / index / log] --> B[kb_core.py<br/>数据层]
    B --> C[check_kb.py<br/>体检]
    B --> D[build_cyber.py<br/>工作台]
    C --> E[_lint_result.json]
    E --> D
    D --> F[赛博工作台.html]
    C --> G[退出码 0/1]
```

```powershell
python _tools\kb.py all
```

内部顺序由脚本保证：**refresh（生成工作台）→ lint（体检）→ refresh（回填结论）**。判据只看退出码。

## 多客户端接入

| 客户端 | 规则从哪里加载 | 改完何时生效 |
|---|---|---|
| **WorkBuddy** | 用户级 `MEMORY.md` 里的启动指针 | 新开会话 |
| **Trae** | `.trae\rules\kb-guard.md` + `~/.trae-cn/user_rules/kb-guard.md` | 重开工作区 |

两个客户端共用同一份 `AGENTS.md`、同一套 `log.md` 的 claim 协议、同一条 `kb.py all`。项目级并发用 `_tools/claim.py` 抢锁，退出码 0 才开工。

## 页面格式（最小版）

```markdown
# 页面名

> 状态：进行中 ｜ 目标线：知识库与工作台（子项） ｜ 档案更新：2026-12-02

## 结论
（前 50 字说完最重要的那句）

## 细节
...

## 相关
- 见 [[另一页]]
```

三个会静默失效的地方：

1. `状态：` 整行不能省——没有它，页面就是“未标注”
2. 状态只认 `进行中 / 完成` 两档
3. `目标线：线名（角色）` 的括号不能省，线名必须在 `index.md` 项目区存在

完整契约见安装后的 `wiki/knowledge/页面契约.md`。

## 四个操作

- **Ingest**：完整读一遍 → 报“3 个要点 + 1 个意外” → 写页 + 更新 `index.md` + 记 `log.md`
- **Query**：先读 `index.md` 定位 → 只读相关页 → 答案带出处
- **File Back**：这条三个月后还有用吗？有用就存
- **Lint**：跑 `kb.py all`。机器判格式，人判矛盾

## 环境要求

- Windows 10/11
- Python 3.8+（核心链路只用标准库）
- 可选：git（版本历史）、WorkBuddy、Trae

## 自定义

- 改 `总纲.md`：写清你的库是干什么的
- 改 `index.md`：项目区一行一条目标线
- 改 `AGENTS.md`：只改“怎么干活”的规则，别把业务事实写进去
- 加页：按 `wiki/knowledge/页面契约.md` 的格式，经验和知识页记得回 `wiki/_索引.md` 补一行

## 不含什么

- 不含任何个人偏好（沟通习惯、设计口味、决策取向）
- 不含任何个人项目、课程、工作内容
- 不含 personal `MEMORY.md` 正文
- 只覆盖 WorkBuddy / Trae；其他客户端按同样的规则入口自行适配

## License

MIT。见 [LICENSE](LICENSE)。

## 致谢

- 设计模式来自 Andrej Karpathy 的 LLM Wiki
- 工作台与体检脚本是在长期自用中迭代出来的，本仓库做了去个人化与双客户端适配
