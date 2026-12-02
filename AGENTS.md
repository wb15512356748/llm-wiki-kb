# AGENTS.md — 知识库发行版

> 这是**发行版仓库**的开发说明书，不是安装后知识库的规则。
> 安装后的知识库规则在 `template/AGENTS.md`；两者别混。

## 这是什么

把一套自用的中文 LLM 知识库抽象成**可一键安装、可开源**的框架：

- `template/` — 安装后复制到用户目录的知识库骨架
- `support/` — 安装器写入的客户端规则与 bat 模板
- `install.ps1` / `install.bat` — 一键安装器
- `README.md` / `LICENSE` — 开源仓库门面

**只保留框架与 WorkBuddy / Trae 的多客户端接入，不含个人偏好、个人项目、个人经验正文。**

## 怎么验证

改完模板或安装器，必须跑一次真实安装：

```powershell
$t="$env:TEMP\llm-kb-test"
if(Test-Path $t){Remove-Item -Recurse -Force $t}
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -Target $t -NoClientConfig -NoShortcut -NoGit -Force
python "$t\_tools\kb.py" status
python "$t\_tools\kb.py" all --full
```

判据：

- `status` 显示 `0 error / 0 warning`
- `all --full` 退出码 0
- `赛博工作台.html` 能生成且页数等于实际页数
- 安装目录里能看到 `.gitignore`（来自 `template/gitignore` 的重命名）

## 别动这些

| 路径 | 为什么 |
|---|---|
| `template/gitignore` | 文件名故意不带点：避免它作为嵌套 `.gitignore` 把 `template/产出/` 也忽略掉。安装器会把它改成 `.gitignore` |
| `template/.trae/rules/kb-guard.md` 里的 `<KB_ROOT>` / `<PYTHON>` | 安装器运行时替换；手改会让安装后的规则指向不存在的路径 |
| `template/AGENTS.md` 的两个机器锚点 | `check_kb` 直接解析，格式不能变 |
| `template/_tools/*.py` 的路径推导 | 全部按 `__file__` 推库根，不写死绝对路径 |

## 踩过的坑

- **不要把个人知识库内容复制进 `template/`**：这个仓库是框架，不是某个人的库
- **不要给 `template/` 放 `.gitignore`**：嵌套忽略会让模板里的 `产出/` 源码进不了仓库；用 `gitignore` 文件名，安装时再改名
- **Python 检测不要只认 `python`**：Windows 上可能是 Store 别名；安装器会实际执行 `sys.executable` 验证
- **首次体检会有两条“从未跑过体检 / L6”的提示**：第一遍落盘后第二遍自动消失；安装器已经跑两遍

## 发布

本地仓库已经是 git。GitHub 推送前确认：

1. `git status` 干净
2. `template/` 里没有个人路径、个人项目名、个人偏好
3. README 的安装步骤与 `install.ps1` 参数一致
4. LICENSE 是 MIT
