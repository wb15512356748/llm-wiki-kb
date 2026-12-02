# -*- coding: utf-8 -*-
"""补缺页工具：只为 `产出\` 下缺档案的文件夹生成骨架页，绝不覆盖已有页。

用法：python _tools/_build_projects.py

改造原因：旧版无条件 open(w) 覆盖全部项目页，且状态/结论从已废弃的
`_总表` 读取。它会把人工更新回退到旧值——真实发生过。

现在的分工：
  - 项目页 = 唯一真源，状态与结论由人/AI 直接维护，脚本不写
  - 本脚本只做一件事：发现缺页就补一个空骨架，并明确提示「待补」
  - 目录容量、扩展名构成只打到 stdout，不写进页（易腐字段已从全部页移除）
"""
import os, re, io, sys, datetime

# 2026-11-06：页名口径与体检侧共用一份实现（`check_project_coverage` 曾经拿原始目录名
# 去比对，含非法字符的文件夹会永久报「缺页」）。同目录导入，脚本直接跑也能 work。
import kb_core

# 路径一律从 kb_core 取：本文件在 `<库根>\_tools\`，库根 = 上两级。
# 不写死任何绝对路径，库改名、换盘、换机器都不用改代码。
HERE = os.path.dirname(os.path.abspath(__file__))
WIKI = os.path.dirname(HERE)
ROOT = kb_core.OUTPUT_AREA
PROJ = os.path.join(WIKI, "wiki", "projects")

SKIP_DIR = {".git", "node_modules", "__pycache__", ".venv", "venv", ".idea",
            ".pytest_cache", ".mypy_cache", ".next", "envs", "Lib", "site-packages"}
DOC_EXT = {".md", ".docx", ".doc", ".txt", ".pdf", ".html", ".pptx", ".xlsx", ".csv"}
# 知识库自身（如果被误放进产出区）不当作产出任务
SKIP_TOP = {os.path.basename(os.path.dirname(HERE))}

# ---------------------------------------------------------------------------
# 2026-11-08 新增：连项目目录里的两个文件一起补。
# 起因：`AGENTS.md`（说明书）与 `_状态.md`（交接面）以前只靠 agent 自觉建，
# 新建项目常常漏——结果是"有版本库但没有说明书"，第二个 agent 接手还要重新摸索。
# 这脚本既已在扫每个项目目录，顺手补这两个骨架成本最低。
# 硬约束不变：**只新建，不覆盖**。已有的一律不动。
# ---------------------------------------------------------------------------
AGENTS_TMPL = """# AGENTS.md — {name}

> 这个项目的说明书。三处分工，不重复：**稳定约束写这里** ｜ 临时交接写 `_状态.md` ｜ 历史判断与结论写 `wiki\\projects\\{wiki}.md`。
> **本页不许写当前进度与卡点**，最多写一句「进度看 `_状态.md`」（判据见库根 `AGENTS.md` 三处职责表）。
> 通用流程（六步 / claim / 收尾）见库根 `AGENTS.md`。

## 开工前先抢锁

```
{python} {claim} {path} --as <你的名字>
```

退出码 0 才动手；`1` 表示有人在做，**只读不写**。收工跑 `--release`。
（路径由生成器按运行它的解释器写入，2026-11-08 改：此前写死 anaconda 那一条，换机器就全是死路径。）

## 这是什么

（待补：一句话说清这个项目做什么。**不许写当前进度与卡点**——那些归 `_状态.md`。）

## 怎么跑

（待补：构建 / 运行命令。没有构建就写实际怎么用，例如「直接打开 index.html」。）

## 别动这些

（待补：不能碰的目录或文件，以及为什么。没有就写「暂无」。）

## 踩过的坑

（待补：只列会再犯的。没有就写「暂无」。）

---
> 骨架由 `_tools\\_build_projects.py` 于 2026-11-08 生成。填完把「待补」删掉。
"""

STATE_TMPL = """# 状态

> **这四行是进度的唯一来源。** 项目页 `wiki\\projects\\{wiki}.md` 只记「是否还活着」与已定型的结论，**不记当下卡在哪**（2026-11-08 划定：会变的东西只放一处）。
> 改这个项目走六步：查「正在做」→ 确认 `git status` 干净 → 填「正在做」→ 改 → `git commit` → 清空。
> 完整表见库根 `AGENTS.md`「改哪都是同一套流程」。

做到哪：（待补）

正在做：空

卡在哪：无

下次从哪：（待补）
"""


def ensure_assets(name, base, safe):
    """补 AGENTS.md 与 _状态.md 骨架。只新建，不覆盖。返回补了哪些。"""
    made = []
    ap = os.path.join(base, "AGENTS.md")
    if not os.path.exists(ap):
        with io.open(ap, "w", encoding="utf-8") as f:
            f.write(AGENTS_TMPL.format(
                name=name, path=base.replace("\\", "/"), wiki=safe,
                # 用运行本脚本的解释器，不写死路径：换机器/换 venv 都不会生成死路径
                python=sys.executable.replace("\\", "/"),
                claim=os.path.join(kb_core.ROOT, "_tools", "claim.py").replace("\\", "/")))
        made.append("AGENTS.md")
    sp = os.path.join(base, "_状态.md")
    if not os.path.exists(sp):
        with io.open(sp, "w", encoding="utf-8") as f:
            f.write(STATE_TMPL.format(wiki=safe))
        made.append("_状态.md")
    return made


def build():
    """扫产出区，给缺页的文件夹补骨架。**只读 + 只新建**，不覆盖任何已有页。"""
    today = datetime.date.today().isoformat()
    # 2026-11-08：跳过 `.` 开头的目录。`产出\.state\` 是 desktop-ops 技能的运行时缓存，
    # 不是任务目录。不跳过的后果实测过：脚本给它生成了 AGENTS.md 与 _状态.md，
    # 让一个缓存目录看起来像个项目。
    dirs = sorted([d for d in os.listdir(ROOT)
                   if os.path.isdir(os.path.join(ROOT, d)) and d not in SKIP_TOP
                   and not d.startswith(".")])

    made, skipped, assets_log = [], [], []
    for d in dirs:
        safe = kb_core.safe_name(d)
        target = os.path.join(PROJ, safe + ".md")
        base = os.path.join(ROOT, d)

        # 先补项目目录里的两个骨架（只新建，不覆盖）。这一步与项目页是否已存在无关——
        # 页有了但 AGENTS.md / _状态.md 缺，是更常见的情况。
        got = ensure_assets(d, base, safe)
        if got:
            assets_log.append((d, got))

        if os.path.exists(target):
            skipped.append(d)
            continue

        docs, total, ext = [], 0, {}
        for r, subdirs, fs in os.walk(base):
            subdirs[:] = [s for s in subdirs if s not in SKIP_DIR]
            for x in fs:
                p = os.path.join(r, x)
                try:
                    total += os.path.getsize(p)
                except OSError:
                    continue
                rel = os.path.relpath(p, base).replace("\\", "/")
                e = os.path.splitext(x)[1].lower()
                if e:
                    ext[e] = ext.get(e, 0) + 1
                if e in DOC_EXT:
                    docs.append(rel)
        docs.sort()
        mix = "、".join("%s×%d" % (k.lstrip("."), v)
                        for k, v in sorted(ext.items(), key=lambda kv: -kv[1])[:6])

        L = ["# " + d, "",
             "> 状态：进行中 ｜ 目标线：待定（待定） ｜ 档案更新：" + today,
             "> 实体位置：`%s`（活的工作目录，本页只做索引，不复制内容）" % base, "",
             "## 结论", "",
             "（待补：一句话说清这条线做到哪了、卡在哪）", ""]
        if mix:
            L += ["## 构成", "", mix, ""]
        L += ["## 文档类文件", ""]
        if docs:
            for f in docs[:12]:
                L.append("- `%s`" % f)
            if len(docs) > 12:
                L.append("- ……另有 %d 个文档" % (len(docs) - 12))
        else:
            L.append("- （无文档类文件，全为代码或数据）")
        L += ["", "## 相关", "", "- 目录：[[index]]", ""]

        with io.open(target, "w", encoding="utf-8") as f:
            f.write("\n".join(L))
        made.append((d, len(docs), total))

    return made, skipped, assets_log


def main():
    made, skipped, assets_log = build()
    print("已有页（未改动）：%d 个" % len(skipped))
    print("新建骨架页：%d 个" % len(made))
    for d, nd, tot in made:
        print("  + %-24s 文档 %2d 个 / 合计 %.1f MB  → 需人工补结论、定目标线"
              % (d, nd, tot / 1048576.0))
    if not made:
        print("  无缺页。")

    print("\n补齐项目内骨架：%d 个目录" % len(assets_log))
    for d, got in assets_log:
        print("  + %-24s %s" % (d, "、".join(got)))
    if not assets_log:
        print("  AGENTS.md 与 _状态.md 均已就位。")

    print("\n提示：本脚本只新建、不覆盖。项目页不写状态与结论；项目内两个骨架填完请删掉「待补」。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
