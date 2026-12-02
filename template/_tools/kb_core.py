# -*- coding: utf-8 -*-
"""kb_core.py — 三个模块共用的唯一数据层（2026-11-06 三模块整合）

谁在用
------
    _cyber_data.py（赛博工作台）   → collect_pages() / parse_lines() / WMAP
    check_kb.py  （每日体检）      → collect_pages() / parse_lines() / 读 LINT_JSON
    kb.py        （单一入口）      → 全部

为什么要有这个文件
------------------
整合前，同一件事在三处各写一遍：
  - 目标线清单硬编码在 `_cyber_data.LINE_ORDER`，index.md 改一条要手改两处，
    漏改的线在导航里掉进「未分组」排最末，且没有任何检查会发现；
  - 页面清单（哪些目录、哪些文件算一页）只存在于 `_cyber_data.collect()`，
    体检那边另有一套 `all_md()`，两边口径本来就不同（体检含 wiki 根，工作台含 index+log）；
  - 体检结论只写进 `log.md`，工作台完全读不到，界面上看不出「上次体检有没有错」。

现在：**页面长什么样、目标线有哪些、体检结论放哪，只在这里定义。**

数据结构契约（改字段必须同步三处：本文件、check_kb.LINT_FIELDS 校验、_neon.js）
--------------------------------------------------------------------------------
PAGE（一页 markdown 的规范表示）
    id       str   主键，"<组>/<页名>"，例 "projects/示例项目"
    g        str   组 id：system | projects | knowledge | experience
    t        str   显示标题（PRETTY 覆盖过的中文名）
    key      str   页名（文件名去 .md），[[双链]] 用它在 WMAP 里查
    path     str   绝对路径
    md       str   原文（log.md 是截断后的）
    status   str   kb_status.status_of() 的结果，未识别为 ""
    tone     str   给界面配色：red / dim / amb / ph / ""
    line     str   目标线名，非项目页恒为 ""；index 里没有的线名视为异常
    role     str   主项 / 子项 / 前身 / 前身·已弃 / 已弃，非项目页恒为 ""
    words    int   纯文本字符数（搜索与卡片摘要用）
    mtime    int   源文件 mtime（epoch 秒），「工作台是否过期」靠它比

LINE（index.md 项目区的一行 = 一条目标线）
    name     str   线名，必须与项目页 `目标线：` 里的线名一致
    status   str   该线状态，必须在 kb_status.STATUS_ENUM 内
    archives list  行内列出的任务档案名（关键词来源）

LINT（每日体检的一份结论，落盘到 _tools/_lint_result.json）
    schema   int   结构版本；不匹配即视为脏数据
    ran_at   str   "YYYY-MM-DD HH:MM"
    ran_ts   float epoch 秒，「体检是否比 md 新」靠它比
    mode     str   manual | daily | full
    ok       bool  无 error 即 True
    errors   list[str]
    warns    list[str]
    linkage  list[{id,name,ok,detail}]  联动点逐项结果
    pages    int   参与体检的页数
    index    {lines,bytes}

只读为主：采集与解析不写任何东西；**唯一例外是 `write_lint()`**——体检结论的落盘实现放在这里，
是为了让「结论长什么样」和「结论存在哪」只有一处定义（调用方是 check_kb.py，别的模块只读）。
原文档写「本文件不写任何东西」，与这个函数自相矛盾，2026-11-06 改正。
"""
import datetime
import io
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WIKI = os.path.join(ROOT, "wiki")
PROJECTS = os.path.join(WIKI, "projects")
KNOWLEDGE = os.path.join(WIKI, "knowledge")
EXPERIENCE = os.path.join(WIKI, "experience")
TOOLS = os.path.join(ROOT, "_tools")
INDEX = os.path.join(ROOT, "index.md")
LOG = os.path.join(ROOT, "log.md")
# 轮转后的历史分卷：`log/YYYY-MM.md`。log.md 只留最近若干条，老的按月份搬出去
# （2026-11-06 加：log.md 已到 125 KB / 130 条，而 claim 协议要求写入前先读它）。
LOG_ARCHIVE_DIR = os.path.join(ROOT, "log")
AGENTS = os.path.join(ROOT, "AGENTS.md")

# 产出区放在库内 `产出\`：两个客户端都用绝对路径访问，库内路径不需要额外授权，
# 产物也不会散落在库外。**全库唯一一份定义**：其它脚本一律 import 这里，不要再各推一次。
DESKTOP = os.path.join(os.path.expanduser("~"), "Desktop")
OUTPUT_AREA = os.path.join(ROOT, "产出")
APPROOT = OUTPUT_AREA                  # 旧名，语义同为产出区，保留兼容
WORKBENCH = os.path.join(OUTPUT_AREA, "知识库工作台美化")
CYBER = os.path.join(WORKBENCH, "赛博工作台.html")
LINT_JSON = os.path.join(TOOLS, "_lint_result.json")

LINT_SCHEMA = 1

# 组：id, 导航英文代号, 中文名。顺序 = 界面顺序
GROUPS = [
    ("system", "SYSTEM", "系统与规则"),
    ("projects", "PROJECTS", "项目档案"),
    ("knowledge", "KNOWLEDGE", "知识条目"),
    ("experience", "EXPERIENCE", "经验案例"),
]

# 文件名本身不好当标题的，在这里给显示名。
# 注意：条数、版本号这类会变的内容不进标题——2026-11-06 前「00 铁律 · 12 条」写死过，
# 铁律重排成 9 条后界面还在报 12。
PRETTY = {
    "index": "总目录",
    "AGENTS": "规则总纲",
    "log": "变更日志",
    "00-铁律": "00 铁律",
    "_索引": "经验与知识全表",
}

# 载体文件（在库根，不在 wiki 下）
SYS_FILES = [
    # 入口层放最前：它是给人/agent 的第一页，工作台导航也照这个顺序排。
    ("总纲.md", "system", "入口总纲"),
    ("index.md", "system", "总目录"),
    ("AGENTS.md", "system", "规则总纲"),
    ("log.md", "system", "变更日志"),
    # wiki 根下的索引页单独收——否则 index 上「见 _索引」会是断链
    (os.path.join("wiki", "_索引.md"), "system", "经验与知识全表"),
]

import sys as _sys
if TOOLS not in _sys.path:
    _sys.path.insert(0, TOOLS)
from kb_status import STATUS_ENUM, TONE, status_of, tail_log  # noqa: E402


def read(p):
    with io.open(p, encoding="utf-8") as f:
        return f.read()


_UNSAFE_NAME = re.compile(r'[\\/:*?"<>|]')


def safe_name(name):
    """目录名 → 可当文件名用的名字。

    2026-11-06 加。补页工具拿目录名造页名（`A:B` → `A_B.md`），而体检侧
    `check_project_coverage()` 拿**原始目录名**去和页名比对——两个口径一旦不同，
    含非法字符的文件夹会永远报「缺页」，而且补页工具下次仍然"跳过已存在"，
    于是这条 error 修不掉。两处都调这一个函数，口径就不会再分叉。
    """
    return _UNSAFE_NAME.sub("_", name)


def all_log_text():
    """当前 `log.md` + 轮转出去的历史分卷，供「查历史」的检查使用。

    轮转之后如果检查仍只读 `log.md`，「历史里有没有 query」这类**跨时间**的判据会在
    搬家后凭空失效——那不是日志有问题，是检查在骗人。需要历史的检查一律走这里；
    只需要「当前格式」的检查（`check_log`）仍然只读 `log.md`。
    """
    parts = []
    if os.path.exists(LOG):
        parts.append(read(LOG))
    if os.path.isdir(LOG_ARCHIVE_DIR):
        for fn in sorted(os.listdir(LOG_ARCHIVE_DIR)):
            if fn.endswith(".md"):
                parts.append(read(os.path.join(LOG_ARCHIVE_DIR, fn)))
    return "\n".join(parts)


def plain(md):
    """去掉标记的纯文本，供搜索与摘要使用（保留原大小写）。

    2026-11-06 修：原来把括号内容整段删掉，「分期车管家(1.0.3)」里的版本号
    从搜索索引里消失，搜 1.0.3 永远搜不到。现在只把括号换成空格、内容保留；
    但要**先把 markdown 链接的目标摘掉**，否则 URL 会全部进索引。
    """
    t = re.sub(r"```.*?```", " ", md, flags=re.S)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r" \1 ", t)
    t = re.sub(r"[|>#*`\[\]]", " ", t)
    t = re.sub(r"[()（）]", " ", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip()


# ---------- 目标线：唯一解析实现（原 _cyber_data.LINE_ORDER 已删除） ----------
ROLE_ORDER = {"主项": 0, "子项": 1, "前身": 2, "前身·已弃": 3, "已弃": 3}
LINE_HDR_RE = re.compile(r"目标线：([^\n（(｜|]{1,20})[（(]([^）)]{0,10})[）)]")
INDEX_LINE_RE = re.compile(r"^- \*\*(.+?)\*\* — (\S+)(?:\s*｜\s*(.*))?$")


def parse_lines(index_md=None):
    """从 index.md 项目区解析目标线，返回有序 LINE 列表。

    这是「目标线顺序」的唯一来源：导航顺序、分组、状态分布全从这里来。
    整合前顺序写死在 `_cyber_data.LINE_ORDER` 里，新增一条线要改两个文件——
    漏改的那条会掉进「未分组」排到导航最末，而且体检不报。
    """
    md = index_md if index_md is not None else read(INDEX)
    out, in_proj = [], False
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("## "):
            in_proj = s.startswith("## 项目")
            continue
        if not in_proj or not s.startswith("- **"):
            continue
        m = INDEX_LINE_RE.match(s)
        if not m:
            continue
        name, status, tail = m.group(1).strip(), m.group(2).strip(), (m.group(3) or "").strip()
        archives = [a for a in re.split(r"[\s｜]+", tail) if a]
        out.append({"name": name, "status": status, "archives": archives})
    return out


def line_of(md):
    """从页头 `> 状态：… ｜ 目标线：X（角色） ｜ …` 取目标线与角色。

    「待定」是 _build_projects.py 生成的骨架页占位值，不是真实目标线：
    直接返回空线名，让该页归到「未分组」，不在导航里造一条 index 没有的线。

    2026-11-06 修：原来这里返回 `("", rl)`，而骨架页的角色也是占位值「待定」——
    它不在 ROLE_ORDER 里，于是**补页工具刚建的那一页立刻让联动 L1b 报 error**
    （L1b 是 error 级，不是 warn）。「补页 → 跑体检」这条官方流程第一步就红，
    谁走谁撞。占位值不是角色，一并清空：线为空时角色本来也无意义。
    """
    m = LINE_HDR_RE.search(md[:600])
    if not m:
        return ("", "")
    ln, rl = m.group(1).strip(), m.group(2).strip()
    if ln == "待定":
        return ("", "")
    return (ln, rl)


# ---------- 页面清单：唯一采集实现 ----------
def collect_pages(log_lines=30):
    """扫描整个库，返回 PAGE 列表（已按分组与目标线排序）。"""
    raw_pages = []
    for rel, g, name in SYS_FILES:
        p = os.path.join(ROOT, rel)
        if not os.path.exists(p):
            continue
        md = read(p)
        if rel.endswith("log.md"):
            # log 只增不减，全量内嵌会把工作台越撑越大
            md = tail_log(md, log_lines)
        raw_pages.append({"g": g, "t": name, "key": os.path.splitext(os.path.basename(p))[0],
                          "md": md, "mt": os.path.getmtime(p), "path": p})

    for sub, g in (("projects", "projects"), ("knowledge", "knowledge"), ("experience", "experience")):
        d = os.path.join(WIKI, sub)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".md"):
                continue
            stem = fn[:-3]
            # 2026-11-06：`_总表` 已废弃（AGENTS.md 明写「不引用、不据它判断、不重建」）。
            # 整合前它还被收进工作台当 projects 组第一项，于是「项目档案 25」和
            # 「PROJECTS 组 26 FILES」两个数字在同一屏上互相打脸。文件留着，不再计数。
            if stem == "_总表":
                continue
            # 注意：不要在这里排除 `.state` 这类点开头的页。
            # 第一版曾把它们过滤掉，结果工作台「项目档案」变成 24，而 index 抬头写 25
            # ——index 第 19 行确实把 `.state(归档)` 列为个人AI技能集的一条档案。
            # 排除它等于制造新的数字不一致，比导航里多一条噪音更糟。
            # 实际做法：留在采集里，在 PRETTY 里给个看得懂的名字。
            p = os.path.join(d, fn)
            raw_pages.append({"g": g, "t": PRETTY.get(stem, stem), "key": stem,
                              "md": read(p), "mt": os.path.getmtime(p), "path": p})

    # 2026-11-06 删掉两处死代码：原来这里有一句「把 _总表 排到 projects 组首位」的
    # sort，以及 order_key 里的 `项目总表 → (99, 9, …)` 分支。而 _总表 在上面
    # `if stem == "_总表": continue` 就已经被排除了——这两段永远跑不到，注释还互相矛盾
    # （一处说"不再计数"，一处说"排到首位"）。留着只会让下一个人以为它还在采集里。
    line_list = parse_lines()
    line_order = [ln["name"] for ln in line_list]

    def order_key(pg):
        if pg["g"] != "projects":
            return (0, 0, "")
        ln, rl = line_of(pg["md"])
        if not ln:
            return (98, 8, pg["t"])
        try:
            li = line_order.index(ln)
        except ValueError:
            li = 90
        return (li, ROLE_ORDER.get(rl, 7), pg["t"])

    ordered = ([pg for pg in raw_pages if pg["g"] != "projects"]
               + sorted([pg for pg in raw_pages if pg["g"] == "projects"], key=order_key))

    pages = []
    for pg in ordered:
        st, tone = status_of(pg["md"])
        ln, rl = line_of(pg["md"]) if pg["g"] == "projects" else ("", "")
        txt = plain(pg["md"])
        pages.append({
            "id": pg["g"] + "/" + pg["key"],
            "g": pg["g"],
            "t": pg["t"],
            "key": pg["key"],
            # 2026-11-06 代码体检：原来这里对非 wiki 页写死 `""`，于是六个系统页
            # （index / AGENTS / log / 总纲 …）的 path 是空串——任何按 path 取文件名、
            # 算相对路径的调用方都会拿到空气（`check_cyber` 因此写了
            # `top["path"] and rel(...) or top["key"]` 这种兜底，日志里就出现「比 log 旧」）。
            # 采集时已经有真实路径了，直接透传，让契约里「path 是绝对路径」这句话成立。
            "path": pg.get("path", ""),
            "md": pg["md"],
            "status": st,
            "tone": tone,
            "line": ln,
            "role": rl,
            "words": len(txt),
            "mtime": int(pg.get("mt", 0)),
            "text": txt,
        })
    return pages


def name_map(pages=None):
    """页名 → (组, 标题)，供 [[双链]] 解析。"""
    pages = pages if pages is not None else collect_pages()
    m = {p["key"]: (p["g"], p["t"]) for p in pages}
    m.setdefault("index", ("system", "总目录"))
    return m


def newest_mtime(pages=None):
    """库内最新一页的 mtime —— 「产物是否过期」的唯一判据基准。"""
    pages = pages if pages is not None else collect_pages()
    if not pages:
        return 0
    return max(p["mtime"] for p in pages)


# ---------- 体检结论：落盘与读取 ----------
def write_lint(payload):
    """体检写盘。只由 check_kb.py 调用。"""
    payload = dict(payload)
    payload["schema"] = LINT_SCHEMA
    with io.open(LINT_JSON, "w", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False, indent=1))
    return LINT_JSON


def load_lint():
    """读体检结论。不存在、损坏、版本不符 → None（界面显示「未检测」，不假装正常）。"""
    if not os.path.exists(LINT_JSON):
        return None
    try:
        with io.open(LINT_JSON, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    if data.get("schema") != LINT_SCHEMA:
        return None
    return data


def lint_is_stale(lint=None):
    """体检结论是否比库内最新一页旧。没有结论也算旧。"""
    lint = lint if lint is not None else load_lint()
    if not lint:
        return True
    return float(lint.get("ran_ts", 0)) < newest_mtime()


def snapshot(links=None):
    """统一快照：三个模块读同一份结构。

    工作台把它渲染成界面，体检拿它做联动校验，kb.py status 拿它打一行摘要。
    """
    pages = collect_pages()
    groups = []
    for gid, code, label in GROUPS:
        groups.append({"id": gid, "code": code, "name": label,
                       "count": len([p for p in pages if p["g"] == gid])})
    lines = parse_lines()
    return {
        "schema": LINT_SCHEMA,
        "built": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "built_ts": datetime.datetime.now().timestamp(),
        "total": len(pages),
        "pages": pages,
        "groups": groups,
        "lines": lines,
        "links": links,
        "lint": load_lint(),
    }
