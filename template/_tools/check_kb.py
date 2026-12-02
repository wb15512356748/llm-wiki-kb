# -*- coding: utf-8 -*-
"""知识库体检：四个 agent 共用一个库时，用它挡住"看起来做完了其实没做"的情况。

用法：
    python _tools\\check_kb.py

退出码：0 = 通过（可能有 warning）；1 = 有 error，不许算完成。
只读**知识库正文**，不改任何 md；唯一的写盘是 `_tools/_lint_result.json`（体检结论缓存，
工作台读它显示「上一轮体检」）。原文档写「只读，不修改任何文件」是错的——它一直在写这个 json。
"""
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# 工作台目录名原来在 kb.py / kb_core.py / check_kb.py / check_links.py 各推一次，
# 改名要改四处。现在只认 kb_core 里那一次；本文件不再自带一份路径推导。
# 2026-11-08 知识库迁到桌面根后，`dirname(ROOT)` 不再等于产出区 —— 凡是要指产出区的，
# 一律用 kb_core.OUTPUT_AREA，不准再反推。
import kb_core  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WIKI = os.path.join(ROOT, "wiki")
PROJECTS = os.path.join(WIKI, "projects")
EXPERIENCE = os.path.join(WIKI, "experience")
TOOLS = os.path.join(ROOT, "_tools")
EXP_MAX = 80          # 蒸馏提示线：到了就该归纳，但不拦新增
EXP_HARD = 85         # 真拦截线：超过说明归纳完全停摆
EXP_CLASS_MAX = 15    # 单类提示线：一类太长就没人读
# 经验条目格式：**A1 · 标题**。00-铁律 与 Z-维护机制 不用这个格式，自然不计入
EXP_PAT = re.compile(r"^\*\*[A-Z]\d+ · ", re.M)
INDEX = os.path.join(ROOT, "index.md")
LOG = os.path.join(ROOT, "log.md")
# 2026-11-06 起 工作台.html 已下线（浅色版），唯一的可视化产物是赛博工作台。
# 路径从 kb_core 取（P2-10：目录名只写一份）。
CYBER = kb_core.CYBER
WORKBENCH = kb_core.WORKBENCH
INSTRUCTION_FILES = ["AGENTS.md", "index.md"]
AGENTS = os.path.join(ROOT, "AGENTS.md")

INDEX_MAX_LINES = 100
INDEX_MAX_BYTES = 4096
# 写入协议严格审计的起始日（2026-11-08 系统体检后定）。
# 此前 `done 多于 claim` 只报 info，理由写在 check_log 里：历史积压不该让今天的人
# 去改历史。但 info 从不阻断，实际结果是**这条提示被完全忽略**——体检里 16 次欠账
# 报了一整天，没有一次写操作因此补上 claim。
# 现在改成：从这一天起，窗口内失衡报 warn；这一天之前的积压不追（也不假装它还清了）。
# 之所以要这条线，是因为不划线就只能二选一：要么永远 info（无效），要么把历史债
# 算在今天头上（永远为真的告警，会训练人忽略所有告警）。
CLAIM_AUDIT_START = "2026-11-09"
CLAIM_AUDIT_SLACK = 2      # 允许的少量偏差：一次 claim 分几批 done 是合理的
# 指令文件上限：超了整份被忽略，不是截断
INSTRUCTION_MAX_BYTES = 65536
# 2026-11-07：`query` 退为**历史类型**，新记录不再使用（全库只写过 1 条）。
# 取舍类结论改由项目页的定版记录承担（`> 定版：` / `> 已否：`，见页面契约一之五）。
# 仍留在元组里，是为了让那 1 条历史记录继续能被解析——和状态枚举「旧词保留在正则里」同一做法：
# 不改写历史，但新页面只用新词。
LOG_TYPES = ("ingest", "query", "lint", "fix", "claim", "done")

# query 停用的界线。类型仍在 LOG_TYPES 里（历史条目要能解析），所以**写新的不会报错**——
# 这层兼容留了个洞：有人继续写 query，`check_log` 会照收。这里补一条拦截：
# 晚于这一天的 query 记录一律提示，否则「停用」只是文档上的一句话。
QUERY_RETIRED = "2026-11-07"
# claim / done 的标记必须来自这两个。写成 `| WorkBuddy` 会让它和 `| wb` 变成两个 actor，
# 于是 claim 永远等不到 done：体检一边误报「有未释放的 claim」，一边漏掉真正的写入冲突。
CLAIM_ACTORS = ("wb", "trae")
# `_backup` 根层最多留几个**日期分组**（不是目录个数）：2026-11-06 复查改口径——
# 按目录数时，一天改十次就把额度吃光（实测 14 个目录全是同一天）。
BACKUP_MAX_DETAIL = 15
# 同一天允许的明细目录数。超过就给一句 info（不判绿），提醒按日合并
BACKUP_SAME_DAY_MAX = 10
# log.md 体积上限：它不是"正文"，而是每个 agent 写入前都要读一遍的控制面文件
LOG_MAX_BYTES = 96 * 1024

errors = []
warns = []
# 第三档：**提示，不参与判绿**。2026-11-06 加。
# 起因：经验达线那条是「容量提醒」，不是「今天该动手」，却记在 warns 里，
# 结果工作台的 LINT 灯天天是黄的（第 1 条 warning 永远不消失）。
# 一条永远为真的告警会训练人忽略所有告警——这正是本库反复踩的坑。
# 现在三档分工：error=坏了 / warn=今天要处理 / info=知道就行。
infos = []
# 联动点结果：写进 _lint_result.json，工作台读它显示「三模块是否还对同一件事说同一句话」
LINKAGE = []


def err(msg):
    errors.append(msg)


def warn(msg):
    warns.append(msg)


def info(msg):
    infos.append(msg)


def read(path):
    with io.open(path, encoding="utf-8") as f:
        return f.read()


def rel(path):
    return os.path.relpath(path, ROOT).replace("\\", "/")


_MD_CACHE = {"sig": None, "files": None}


def _walk_sig():
    """目录树签名：路径 + mtime 的摘要。用它判断缓存是否失效。"""
    items = []
    for base, dirs, files in os.walk(ROOT):
        segs = set(os.path.normpath(base).split(os.sep))
        if segs & EXCLUDE_DIRS:
            dirs[:] = []
            continue
        for fn in files:
            if fn.endswith(".md"):
                p = os.path.join(base, fn)
                try:
                    items.append("%s|%d" % (p, os.path.getmtime(p)))
                except OSError:
                    pass
    return hashlib.md5("\n".join(sorted(items)).encode("utf-8")).hexdigest()


# 排除目录用**路径段**比较，不用子串：原来写 `seg in base`，
# `wiki\logistics.md` 这种名字里带 log 的路径会被误排，反过来 `_backup2` 又排不掉。
EXCLUDE_DIRS = {".git", ".trae", "_backup", "_source", "_archived", ".workbuddy", "log", "产出", "杂活", "raw"}
# 2026-11-08 加 `产出`：产出区搬进库内后，`all_md()` 会把产出目录里的 md 也当"知识库页"校验。
# 实测代价是 4 条假 error —— venv 里 `onnxruntime/Privacy.md` 的相对链接指向包外文件，
# 那是第三方包的文档，不是本库的页。产出物的正确性由各项目自己的仓库负责，本库不代管。
# **注意**：加这一段的副作用是 `产出\` 下的 md 不再被任何"页"级检查覆盖（含孤立页、页名规范），
# 这是有意的——它们不是 wiki 页。
#
# 2026-11-08 再加 `杂活`：一次性任务的临时工作区（与 `产出\` 平级，不是其子目录）。
# 不加的后果是具体且确定的：`杂活\_说明.md` 会被算进孤立页告警，一次任务产出两三份 md
# 就多两三条假 warning，而"零 warning"是本库的收尾判据——假告警会把真告警淹掉。
#
# 2026-11-09 再加 `raw`：原文/证据区。当天它从「只读」改成「只追加」，成了 agent 会往里写的目录。
# 实测当时 `all_md()` 已把 `raw\README.md` 算进 63 个 md（原本只有 1 个文件，没暴露问题）；
# 而用户已定规矩「给 agent 的文件都先进 raw」，以后必有网页裁剪的 .md 文章进来——
# 那些不是知识页，没有 `## 结论`、没有状态词，一旦进 `all_md()` 就是整批 schema error。
# 排除代价：`raw\` 下的 md 不再被孤立页 / 页名规范检查覆盖，这是有意的，它们是证据不是页。


def all_md():
    """全库 md（已排除非正文目录）。带缓存：一轮体检里被调用 7 次，每次重走一遍目录树。

    2026-11-06 两处改动：
    ① 排除目录改按**路径段**判断（原实现是子串包含，名字里带 log/_backup 的路径会误伤）；
    ② 排除 `log/`——轮转出去的历史分卷不是"正文"，把它算进来会让三个月前的
       历史链接被当成今天的死链报出来；
    ③ 加缓存 + 目录签名：同一轮里复用，md 一变签名就变，不会读到旧清单。
    """
    sig = _walk_sig()
    if _MD_CACHE["files"] is not None and _MD_CACHE["sig"] == sig:
        return list(_MD_CACHE["files"])
    out = []
    for base, _, files in os.walk(ROOT):
        segs = set(os.path.normpath(base).split(os.sep))
        if segs & EXCLUDE_DIRS:
            continue
        for fn in files:
            if fn.endswith(".md"):
                out.append(os.path.join(base, fn))
    _MD_CACHE["sig"], _MD_CACHE["files"] = sig, out
    return list(out)


def check_index():
    if not os.path.exists(INDEX):
        err("index.md 不存在")
        return
    text = read(INDEX)
    lines = text.splitlines()
    n_lines, n_bytes = len(lines), os.path.getsize(INDEX)
    if n_lines > INDEX_MAX_LINES:
        err("index.md 超行数上限：%d 行 > %d" % (n_lines, INDEX_MAX_LINES))
    if n_bytes > INDEX_MAX_BYTES:
        err("index.md 超字节上限：%d 字节 > %d（中文 UTF-8 每字 3 字节）" % (n_bytes, INDEX_MAX_BYTES))
    thin = []
    for i, line in enumerate(lines, 1):
        s = line.strip()
        if not s.startswith("- ") or "—" not in s:
            continue
        tail = s.split("—", 1)[1]
        kw = [t for t in re.split(r"[\s｜|]+", tail) if t]
        if len(kw) < 3:
            thin.append((i, len(kw), s[:40]))
    for i, k, snip in thin:
        warn("index.md 第 %d 行关键词只有 %d 个（规则要求至少 3 个）：%s" % (i, k, snip))
    check_index_lines(lines)
    return n_lines, n_bytes


LINE_ROW = re.compile(r"^- \*\*(.+?)\*\* — (\S+)")


def check_index_lines(lines):
    """index.md「项目」区每行是一条目标线，状态必须落在枚举内。

    2026-11-06 新增：目标线没有对应的档案页（页面都在 wiki/projects，记的是具体任务），
    所以 check_project_pages 永远扫不到它们——`课程实验与报告 — 混合` 这种非法状态
    在 index 里躺了至少一天没人发现。这条检查补的就是这个盲区。
    """
    try:
        import kb_status
        enum = kb_status.STATUS_ENUM
    except Exception as e:
        warn("无法加载状态枚举，index 目标线状态未校验：%s" % e)
        return
    in_proj = False
    for i, line in enumerate(lines, 1):
        s = line.strip()
        if s.startswith("## "):
            in_proj = s.startswith("## 项目")
            continue
        if not in_proj or not s.startswith("- **"):
            continue
        m = LINE_ROW.match(s)
        if not m:
            warn("index.md 第 %d 行项目条目格式不合规（应为 `- **线名** — 状态 ｜ …`）：%s"
                 % (i, s[:40]))
            continue
        name, status = m.group(1), m.group(2)
        if status not in enum:
            err("index.md 第 %d 行「%s」的状态 `%s` 不在枚举内（%s）—— "
                "目标线没有对应页面，这一行是它唯一的记录"
                % (i, name, status, "/".join(enum)))


def check_log():
    if not os.path.exists(LOG):
        err("log.md 不存在")
        return
    text = read(LOG)
    pat = re.compile(r"^## \[(\d{4}-\d{2}-\d{2})\] (\w+) \| (.+)$")
    last = {}
    tally = {}          # 审计期内的 actor -> {"claim": n, "done": n}，失衡会报 warn
    legacy = {}         # CLAIM_AUDIT_START 之前的积压，只做说明、不判失败
    bad = 0
    for i, line in enumerate(text.splitlines(), 1):
        if not line.startswith("## "):
            continue
        m = pat.match(line)
        if not m:
            err("log.md 第 %d 行格式不合规（应为 `## [YYYY-MM-DD] 类型 | 说明`）：%s" % (i, line[:50]))
            bad += 1
            continue
        date, kind, who = m.groups()
        if kind not in LOG_TYPES:
            err("log.md 第 %d 行类型 `%s` 不在 %s 内" % (i, kind, "/".join(LOG_TYPES)))
            bad += 1
            continue
        try:
            time.strptime(date, "%Y-%m-%d")
        except ValueError:
            err("log.md 第 %d 行日期不合法：%s" % (i, date))
            bad += 1
            continue
        actor = who.split()[0].strip().lower()
        if kind in ("claim", "done"):
            # 2026-11-06 修：原来不校验标记名，`claim | wb` 配 `done | WorkBuddy` 会被算成
            # 两个 actor，claim 永远释放不掉。标记只认 CLAIM_ACTORS 四个。
            if actor not in CLAIM_ACTORS:
                err("log.md 第 %d 行 %s 的标记 `%s` 不在 %s 内 —— 换个写法会让同一个 agent "
                    "被当成两个人，claim 永远等不到 done"
                    % (i, kind, actor, "/".join(CLAIM_ACTORS)))
                bad += 1
                continue
            last[actor] = kind
            bucket = tally if date >= CLAIM_AUDIT_START else legacy
            bucket.setdefault(actor, {"claim": 0, "done": 0})[kind] += 1
    for actor, kind in sorted(last.items()):
        if kind == "claim":
            warn("log.md 里 %s 有一条未释放的 claim —— 另一边开工前应先确认它是否还在写" % actor)

    # 2026-11-08 改：原来对**全量**计数差只报 info，结果这条提示被完全忽略——16 次
    # 欠账报了一整天，一次写操作也没因此补上 claim。info 不阻断，就等于不存在。
    # 现在分两笔账：审计期（CLAIM_AUDIT_START 起）内的失衡报 warn，之前的积压只说明。
    # 这样既不追历史债，也不让"现在正在绕过协议"匿名通过。
    for actor in sorted(tally):
        c, d = tally[actor]["claim"], tally[actor]["done"]
        if d > c + CLAIM_AUDIT_SLACK:
            warn("写入协议：%s 起严格审计，%s 的 done 比 claim 多 %d 次（%d done / %d claim）"
                 " —— 协议正在被绕过。下次动 wiki / index / log 前先追加一行 claim，"
                 "干完再追加 done" % (CLAIM_AUDIT_START, actor, d - c, d, c))
    for actor in sorted(legacy):
        c, d = legacy[actor]["claim"], legacy[actor]["done"]
        if d > c:
            info("%s 之前的历史积压：%s 的 done 比 claim 多 %d 次（%d / %d）—— 不追，"
                 "仅供参考；严格审计从 %s 起算"
                 % (CLAIM_AUDIT_START, actor, d - c, d, c, CLAIM_AUDIT_START))

    # 体积：log.md 是每个 agent 写入前都要读的文件（claim 协议），它有硬成本。
    size = os.path.getsize(LOG)
    if size > LOG_MAX_BYTES:
        warn("log.md 已 %.0f KB（上限 %d KB）—— 跑一次 `kb.py rotate`，把老条目按月搬进 "
             "`log/YYYY-MM.md`；不轮转的话每轮开工的固定成本都在涨"
             % (size / 1024.0, LOG_MAX_BYTES // 1024))
    return bad


def strip_code(text):
    """去掉 ``` 代码块与 `行内代码`：里面的示例链接不是真链接。"""
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    return re.sub(r"`[^`\n]*`", "", text)


def link_targets(text):
    """抽出 [[页名]] 与 [文字](路径) 两类引用。"""
    text = strip_code(text)
    targets = []
    for m in re.finditer(r"\[\[([^\]|#]+)", text):
        targets.append(("wiki", m.group(1).strip()))
    for m in re.finditer(r"(?<!!)\[([^\]]*)\]\(([^)]+)\)", text):
        t = m.group(2).strip()
        if t.startswith(("http://", "https://", "mailto:", "#", "file:")):
            continue
        targets.append(("path", t.split("#", 1)[0]))
    return targets


def build_name_map():
    """页名 -> 真实路径，供 [[..]] 解析。"""
    m = {}
    for p in all_md():
        stem = os.path.splitext(os.path.basename(p))[0]
        m.setdefault(stem, p)
    return m


def check_wikilinks(name_map):
    """wiki 死链：`[[页名]]` 与 `[文字](路径)` 的目标必须存在。

    2026-11-06 改名（代码体检）：原名 `check_links`，与本文件里 `import check_links`
    （四工具链接状态的模块）**同名**。虽然一个是函数、一个是函数内局部 import，
    Python 不会冲突，但读代码时「check_links(...) 调的到底是哪个」每次都要想一遍；
    而且这种同名会让 `grep check_links` 的结果一半是模块、一半是函数。
    """
    dead = 0
    for p in all_md():
        text = read(p)
        for kind, t in link_targets(text):
            if kind == "wiki":
                if t not in name_map and not os.path.exists(os.path.join(ROOT, t + ".md")):
                    err("%s 里的 [[%s]] 指向不存在的页面" % (rel(p), t))
                    dead += 1
                continue
            cand = [os.path.join(os.path.dirname(p), t), os.path.join(ROOT, t), os.path.join(WIKI, t)]
            if not any(os.path.exists(c) for c in cand):
                err("%s 里的链接指向不存在的文件：%s" % (rel(p), t))
                dead += 1
    return dead


def project_status(md):
    """状态口径的唯一实现在 kb_status.py，本文件不再自带一份（2026-11-06 合并）。"""
    import kb_status
    label, _tone = kb_status.status_of(md)
    return label or None


def check_project_pages():
    """状态必须落在固定枚举内，否则工作台的状态分布会静默少算一个。

    枚举文案从 kb_status.STATUS_ENUM 现取，不再手写一份——手写那份在拆出「待补充」
    之后立刻就会过期。
    """
    if not os.path.isdir(PROJECTS):
        err("wiki/projects 不存在")
        return
    import kb_status
    enum_text = "/".join(kb_status.STATUS_ENUM)
    for fn in sorted(os.listdir(PROJECTS)):
        if not fn.endswith(".md") or fn.startswith("_"):
            continue
        if project_status(read(os.path.join(PROJECTS, fn))) is None:
            warn(
                "项目页 %s 的状态不在枚举内（%s）—— 工作台会静默漏掉它"
                % (fn, enum_text)
            )


def check_status_vocab():
    """有 `状态：` 行、但解析器认不出枚举词的页 → warn。

    2026-11-06 复查加。原来只有项目页被 `check_project_pages()` 看，知识页写
    「已落地 / 持续更新 / 可用（已实测）」时 `status_of()` 返回空，工作台显示
    「未标注」——**写了不等于认了，而"没写"和"认不出"在界面上长得一模一样**。
    实测当天 6 页（含 `环境与资产` 这种最该标明"这条有多新"的页）就是这样丢的状态。
    现在把两件事分开：认不出就报，且把原词报出来，一眼能看出该补映射还是该改页面。
    """
    import kb_status
    bad = []
    for base in (PROJECTS, KNOWLEDGE, EXPERIENCE):
        if not os.path.isdir(base):
            continue
        for fn in sorted(os.listdir(base)):
            if not fn.endswith(".md"):
                continue
            md = read(os.path.join(base, fn))
            m = re.search(r"状态[：:]\s*([^\n｜|]{0,40})", md[:800])
            if not m:
                continue
            label, _tone = kb_status.status_of(md)
            if not label:
                bad.append("%s（「%s」）" % (fn[:-3], m.group(1).strip()[:16]))
    if bad:
        warn("状态词不在枚举内、被解析器丢弃共 %d 页：%s —— 界面会显示「未标注」，"
             "读起来像没写；补进 kb_status.STATUS_RULES 或改用枚举词"
             % (len(bad), "、".join(bad[:6])))


# 会话日志的摄入台账。放在 _tools 而不是 wiki：它是运行数据，不是知识页。
# 只扫库根 `.workbuddy/memory/`——客户端在库里开会话时日志写这里。
# 不扫库外的 `Desktop/AI工作区`：那是本机旧约定，换台机器不该被别人的日志干扰。
WORKSPACE = ""
ROOT_MEM = os.path.join(ROOT, ".workbuddy", "memory")
INGEST_LEDGER = os.path.join(TOOLS, "_ingest_ledger.json")
INGEST_BACKLOG_MAX = 3


# 已下线产物留下的旧说法。只查 wiki（正文），且允许三处「讲这件事本身」的页：
#   - 页面契约：它就是这条检查的定义处，必须能写出这些词
#   - 三模块整合体系：G17 记的是"当年怎么错的"，属历史
#   - 多agent接入矩阵：说明「原来那句已作废」，引用是必要的
# 判据只认"断言式"的短语组合，不认单词——单说"工作台"满天飞，那样扫必误报。
RETIRED_PHRASES = ("两个工作台读同一", "收尾三步", "都显示同一结果")
RETIRED_ALLOW = {
    "wiki/knowledge/页面契约.md",
    "wiki/knowledge/三模块整合体系.md",
    "wiki/knowledge/多agent接入矩阵.md",
}


def check_retired_phrases():
    """还有没有页面在拿已下线的产物当事实说 → warn。

    2026-11-06 复查加。`多agent接入矩阵` 里那句「两个工作台读同一结果」在浅色工作台
    下线后还活了半天，L8 只扫 `_neon.js`，扫不到 wiki。
    为什么不做"全库 grep 一个词"：这些词在历史页和"已作废"说明里会**合法出现**，
    硬扫必然误报；误报比漏报更坏（会训练人忽略告警）。所以用允许清单把三处讲道理的地方
    圈出来，只抓"新出现的断言"。清单里的文件若被删，这里会报一句 info，提醒瘦身。
    """
    stale = [r for r in sorted(RETIRED_ALLOW)
             if not os.path.exists(os.path.join(ROOT, r.replace("/", os.sep)))]
    hits = []
    if os.path.isdir(WIKI):
        for base, _, fs in os.walk(WIKI):
            for f in sorted(fs):
                if not f.endswith(".md"):
                    continue
                p = os.path.join(base, f)
                rel = os.path.relpath(p, ROOT).replace(os.sep, "/")
                if rel in RETIRED_ALLOW:
                    continue
                body = read(p)
                for ph in RETIRED_PHRASES:
                    if ph in body:
                        hits.append("%s「%s」" % (rel, ph))
    if hits:
        warn("还在用已下线的说法：%s —— 浅色 `工作台.html` 2026-11-06 已下线，"
             "别把「两个工作台」当事实；确属历史叙述就加进 `RETIRED_ALLOW` 并写明理由"
             % "；".join(hits[:4]))
    if stale:
        info("下线词允许清单里 %d 个文件已不存在：%s —— 清单该瘦身了"
             % (len(stale), "、".join(stale)))


def check_ingest_backlog():
    """摄入欠账：台账里没有、且早于 D+1 的会话日志超过 3 份就报。

    2026-11-06 复查加。四个操作里 Ingest 排第一，却**是唯一没有任何判据的**：
    定版记录有 L9 + 格式校验，lint 有退出码，fix 有格式校验，只有 ingest 什么都没有。
    实测当天 54 份日期日志、其中 26 份是 11-05 及更早，而库里 ingest 记录只有 4 条——
    欠了多少谁也答不上来，因为台账根本不存在。
    台账 `_tools/_ingest_ledger.json`：{"logs": [{dir, date, done_at, verdict}]}。
    """
    if not os.path.isdir(WORKSPACE) and not os.path.isdir(ROOT_MEM):
        return
    done = set()
    if os.path.exists(INGEST_LEDGER):
        try:
            with io.open(INGEST_LEDGER, encoding="utf-8") as f:
                for e in json.load(f).get("logs", []):
                    done.add((e.get("dir"), e.get("date")))
        except Exception as e:
            warn("ingest 台账读不了（%s）—— 欠账无法判定" % e)
            return
    import datetime
    today = datetime.date.today()
    hard = (today - datetime.timedelta(days=2)).isoformat()   # D+1 之外再留一天缓冲
    soft = (today - datetime.timedelta(days=1)).isoformat()
    overdue, recent = [], []
    # 两路日志落点：会话工作区（老）＋ 库根（新）。键沿用台账里的 `dir`：
    # 工作区用会话目录名，库根用库名——11-06/11-07 那两条就是这么登的。
    sources = []
    if os.path.isdir(WORKSPACE):
        for d in sorted(os.listdir(WORKSPACE)):
            sources.append((d, os.path.join(WORKSPACE, d, ".workbuddy", "memory")))
    if os.path.isdir(ROOT_MEM):
        sources.append((os.path.basename(ROOT), ROOT_MEM))
    for d, mem in sources:
        if not os.path.isdir(mem):
            continue
        for fn in sorted(os.listdir(mem)):
            m = re.match(r"(\d{4}-\d{2}-\d{2})\.md$", fn)
            if not m:
                continue
            day = m.group(1)
            if (d, day) in done:
                continue
            if day <= hard:
                overdue.append("%s/%s" % (d, day))
            elif day == soft:
                recent.append("%s/%s" % (d, day))
    if len(overdue) > INGEST_BACKLOG_MAX:
        warn("会话日志摄入欠账 %d 份（台账里没有、且早于 D+1）：%s%s —— "
             "跑一轮摄入，把结论写进 `_tools/_ingest_ledger.json`；"
             "已经消化过的也要登记，否则欠账永远算不清"
             % (len(overdue), "、".join(overdue[:3]), " 等" if len(overdue) > 3 else ""))
    if recent:
        info("昨天的会话日志 %d 份待摄入（按 D+1 规则今天该处理）：%s"
             % (len(recent), "、".join(recent[:3])))


def check_project_coverage():
    """产出区每个任务文件夹都必须有同名档案页，否则工作台与实际任务脱节。
    2026-11-05 前没有任何检查，6 个新建任务因此漏页无人发现。

    2026-11-06 修口径：补页工具会把目录名里的 `\\ / : * ? " < > |` 换成 `_` 再造页名，
    而这里原来拿**原始目录名**比对。两者口径不同的后果是：出现一个 `A:B` 这样的文件夹，
    页是 `A_B.md`，本函数却永远报「缺页」，而补页工具下次照样跳过——一条修不掉的 error。
    现在两处共用 `kb_core.safe_name()`。
    """
    parent = kb_core.OUTPUT_AREA
    if not os.path.isdir(parent) or not os.path.isdir(PROJECTS):
        return
    have = {f[:-3] for f in os.listdir(PROJECTS) if f.endswith(".md")}
    for d in sorted(os.listdir(parent)):
        if not os.path.isdir(os.path.join(parent, d)):
            continue
        # 2026-11-08：`.` 开头的一律跳过。`产出\.state\` 是 desktop-ops 技能的运行时缓存，
        # 不是任务目录。此前它能蒙混过关纯属巧合——`wiki\projects\.state.md` 恰好存在，
        # 所以「有目录没页」这条检查一直没响。页一旦被移走，就会变成每天一条 error。
        if d.startswith("."):
            continue
        if kb_core.safe_name(d) not in have:
            err(
                "产出区有任务文件夹但没有项目页：%s —— 先跑 _tools/_build_projects.py 补骨架"
                "（只补缺页，不覆盖），再补结论与目标线" % d
            )


def check_orphans():
    """wiki 下没有被 index.md 或任何页面链到的页。

    2026-11-06 修两个盲区：
    ① 原来 `stem.startswith("_")` 直接跳过——`_索引`、`_总表` 这类下划线页
       全库零引用也不会报。现在只跳过显式列出的废弃页（`_总表`）。
    ② 原来用 `stem in index_text` 子串判断：「A-证据」会命中「A-证据不足就下结论」，
       一个长得像的名字就能把孤立页藏起来。现在要求整词命中。
    """
    if not os.path.exists(INDEX):
        return
    index_text = read(INDEX)
    inbound = {}
    for p in all_md():
        for kind, t in link_targets(read(p)):
            if kind == "wiki":
                inbound.setdefault(t, set()).add(rel(p))
            else:
                stem = os.path.splitext(os.path.basename(t))[0]
                inbound.setdefault(stem, set()).add(rel(p))
    orphans = []
    for p in all_md():
        if not p.startswith(WIKI):
            continue
        stem = os.path.splitext(os.path.basename(p))[0]
        # 只放过「明确废弃、且规则上不要求被链」的页，不再一刀切跳过所有下划线页
        if stem in ("_总表",):
            continue
        if re.search(r"(?<![\w\-])%s(?![\w\-])" % re.escape(stem), index_text):
            continue
        srcs = inbound.get(stem, set()) - {rel(p)}
        if not srcs:
            orphans.append(rel(p))
    for o in orphans:
        warn("孤立页（index.md 没提、也没有任何页链过去）：%s" % o)
    return len(orphans)


def check_instruction_size():
    for fn in INSTRUCTION_FILES:
        p = os.path.join(ROOT, fn)
        if not os.path.exists(p):
            err("%s 不存在" % fn)
            continue
        n = os.path.getsize(p)
        if n > INSTRUCTION_MAX_BYTES:
            err("%s 超过指令文件上限：%d 字节 > %d，会被整份忽略"
                % (fn, n, INSTRUCTION_MAX_BYTES))


def check_cyber():
    """赛博工作台是唯一的可视化产物，忘跑 build_cyber.py 就会交付旧内容。

    2026-11-06 修：文件不存在时原来直接 return，而 check_links_state 又把「入口可达」
    这一项过滤掉（注释写「由 check_cyber 单独报」）——两边互相推卸，结果产物整个被删
    也报 0 error / 0 warning。现在「入口是否可达」由本函数**独家负责**，两种情况都报：
    不存在 → error（产物没了，不是落后）；比 md 旧 → warn（库外产物，不判死）。

    2026-11-06 二次修「过期」的基准：原来扫 `all_md()`（56 个 md，含 raw/、_tools/agents/、
    .workbuddy/），而工作台只渲染 50 页，`build_cyber` 自己又用 `kb_core.newest_mtime(pages)`。
    同一个问题三份实现、三个答案——出现「build_cyber 说不旧、lint 说旧」时没人知道信谁。
    现在统一取 `kb_core.newest_mtime()`：谁被渲染，谁才决定产物该不该刷新。
    """
    if not os.path.exists(CYBER):
        err("赛博工作台不存在：%s —— 唯一的可视化产物没了，跑 知识库工作台美化\\build_cyber.py"
            % CYBER)
        return
    import kb_core
    pages = kb_core.collect_pages()
    newest = kb_core.newest_mtime(pages)
    if not newest:
        return
    top = max(pages, key=lambda p: p["mtime"])
    if os.path.getmtime(CYBER) < newest:
        warn(
            "赛博工作台比 %s 旧 %d 秒 —— 跑 知识库工作台美化\\build_cyber.py"
            % (top["path"] and rel(top["path"]) or top["key"], int(newest - os.path.getmtime(CYBER)))
        )


def check_links_state():
    """客户端链接状态：已接入的客户端掉线/降级要说。
    判据只有 check_links.py 一份，这里不另起一套。"""
    try:
        import check_links
        data = check_links.detect()
    except Exception as e:
        warn("链接状态检测失败：%s" % e)
        return
    for t in data["tools"]:
        if t["state"] == "linked":
            continue
        # 「入口可达」由 check_cyber 单独报，这里不重复。
        # `na` 是「本项不适用」（如没配 MCP），不是异常。
        bad = [c["n"] for c in t["checks"] if c["s"] not in ("ok", "na") and c["k"] != "入口可达"]
        if bad:
            warn("%s 链接状态「%s」——%s" % (t["name"], t["label"], "；".join(bad[:2])))


def check_experience():
    """经验库容量：80 是蒸馏提示线，85 才是硬拦截，另按单类长度提示。

    2026-11-06 之前是「到 80 就报错」，硬墙会逼人为腾位置把不相关的条目硬并——
    那是拿信息换配额。改成两档：到 80 提醒该归纳，超 85 才判失败。
    单类上限的理由不同：总量控制会掩盖分布失衡（D 类 14 条 vs G 类 3 条），
    而一类太长没人读，这才是真约束。
    """
    if not os.path.isdir(EXPERIENCE):
        err("wiki/experience 不存在")
        return None
    per, total = {}, 0
    for fn in sorted(os.listdir(EXPERIENCE)):
        if not fn.endswith(".md"):
            continue
        n = len(EXP_PAT.findall(read(os.path.join(EXPERIENCE, fn))))
        if n:
            per[fn[0]] = n
        total += n
    brief = "、".join("%s %d" % (k, v) for k, v in per.items())

    if total > EXP_HARD:
        err("经验 %d 条，超硬上限 %d（%s）—— 归纳已停摆，按 Z 页做蒸馏后再新增"
            % (total, EXP_HARD, brief))
    elif total >= EXP_MAX:
        # 2026-11-06 改措辞：原话是「先看看有没有同类可并」，但实测 80 条里按关键词
        # Jaccard 算没有任何一对 ≥0.3 —— 没有可合并的重复。那句提示会把人引去"去重"，
        # 而真正该做的是标注失效和提炼上位规则。
        # 2026-11-06 二次改档：这条从 warn 降到 info。它是容量提醒，不是"今天该动手"，
        # 挂在 warns 里的后果是工作台 LINT 灯天天黄——而永远亮着的黄灯等于没有黄灯。
        info("经验 %d 条，已达提示线 %d（%s）—— 可以继续新增。到线时按这个顺序做："
             "① 标注失效（哪条已被推翻）② 提炼上位规则 ③ 写 skill；"
             "**合并同类排最后**，且要先按三问判同（同根因／同正解／换域还成立）——"
             "实测字面 Jaccard 为 0，但人工复核仍有语义重复（见 Z 页 2026-11-08 更正）"
             % (total, EXP_MAX, brief))

    heavy = [(k, v) for k, v in per.items() if v > EXP_CLASS_MAX]
    for k, v in heavy:
        info("%s 类 %d 条，超单类提示线 %d —— 一类太长没人读完：优先提炼上位规则或按子主题拆分，"
             "别只为凑数合并" % (k, v, EXP_CLASS_MAX))
    return total


IRONLAW = os.path.join(EXPERIENCE, "00-铁律.md")
IRONLAW_EXPECT = 9
IRONLAW_PAT = re.compile(r"^\d+\. \*\*", re.M)


def check_ironlaw():
    """铁律层条数。2026-11-06 从 12 条重排为 9 条（合并 3、下沉 1、新增 1）。

    只给 WARN 不给 ERROR：重排是价值判断，不该被脚本判死。这条检查的作用是
    **让「铁律悄悄变多」这件事被看见**——铁律一旦膨胀回 15 条，等于又回到没人读的状态。
    """
    if not os.path.exists(IRONLAW):
        err("wiki/experience/00-铁律.md 不存在 —— 必读层没了")
        return None
    n = len(IRONLAW_PAT.findall(read(IRONLAW)))
    if n != IRONLAW_EXPECT:
        warn("铁律 %d 条，与本轮约定（%d 条）不一致 —— 是重排了就同步 IRONLAW_EXPECT，"
             "是随手加的就先停手：铁律层不允许膨胀" % (n, IRONLAW_EXPECT))
    return n


def check_backup():
    """备份被删了还体检通过，是最危险的假成功。

    2026-11-06 调整：`_backup` / `_source` 已从版本库排除（.gitignore 里那两条），
    新 clone 出来的库里本来就没有这两个目录。那时报 error 会让体检永远红着，
    而且只能靠造一个假备份骗过检查——那比不检查更糟。
    所以现在：**目录不存在 → warn**（提示自建）；**目录存在但是空的 → 仍然 error**
    （那说明备份被清空了，是真危险）。
    """
    for d in ("_backup", "_source"):
        p = os.path.join(ROOT, d)
        if not os.path.isdir(p):
            hint = "_backup\\<日期>\\<事项>\\" if d == "_backup" else "_source\\"
            warn("备份目录 %s 不存在 —— git 已排除该目录，新 clone 的库需要自建："
                 "先建 %s 再复制原件" % (d, hint))
            continue
        n = sum(len(fs) for _, _, fs in os.walk(p))
        if n == 0:
            err("备份目录 %s 是空的 —— 唯一的回退点没了" % d)


def check_backup_refs():
    """wiki 里写的备份路径必须真的还在，根层明细也不能无限长。

    2026-11-06 加。备份目录超过阈值时，旧目录会被搬进 `_backup/_merged/<月份>/`，
    搬完 wiki 里那句「原件在 `_backup\\<旧目录>\\`」就指向空气——11-05 那轮搬了 11 个，
    实测立刻出现 2 条死引用，而当时体检 0 warning。**备份路径是回退的唯一线索，
    指错了等于没有回退点**，比「没写备份」更坏：写了会让人以为能回退，于是不去另存。

    两条判据：
    1. wiki 内出现的 `_backup/<日期>-...` 路径必须存在。只查 wiki（写的是当前事实），
       不查 log.md（历史记录，写的时候确实在那个位置）。
    2. `_backup` 根层的**日期分组** > 15 个就提示合并（2026-11-06 由「目录个数」改成
       「天数」：按目录数时一天十次改动就把额度用光）。这条规矩原来只写在 AGENTS.md 里，
       从没人执行过——同「好答案归档」，没有机器判据的约定等于没写。
    """
    # 前一个字符不能是路径分隔符：`知识库工作台美化\_backup\...` 是库外的另一处 _backup，
    # 相对本库解析当然不存在——那是假阳性不是缺陷（2026-11-06 实测踩到这一条）
    pat = re.compile(r"(?<![\\/])_backup[\\/](\d{4}-\d{2}-\d{2}[^\s`|）（），、；。]*)")
    bad = []
    seen = set()
    for p in all_md():
        # 只看 wiki：log.md 是历史记录（写的时候确实在那），.workbuddy/ 是自动化私有记忆
        if not rel(p).startswith("wiki/"):
            continue
        for m in pat.finditer(read(p)):
            sub = m.group(1).replace("\\", "/").rstrip("/")
            key = (rel(p), sub)
            if key in seen:
                continue
            seen.add(key)
            if not os.path.exists(os.path.join(ROOT, "_backup", sub)):
                bad.append("%s → `_backup/%s`" % (rel(p), sub))
    if bad:
        warn("备份路径指向不存在的目录（搬家后最容易断）：" + "；".join(bad[:3]))

    # 计数按**日期分组**，不按目录个数。
    # 2026-11-06 复查改：旧的 `<日期>-<事项>` 与新的 `<日期>\<事项>` 都归到同一天，
    # 一天十次改动只占一个额度。原来数目录个数，实测 14 个目录全是 2026-11-06 一天，
    # 额度被自己的命名法用光、第二天必然告警——"永远要人手工合并"的告警就是噪音。
    d = os.path.join(ROOT, "_backup")
    if os.path.isdir(d):
        groups = {}
        for x in os.listdir(d):
            if not os.path.isdir(os.path.join(d, x)) or x.startswith("_"):
                continue
            m = re.match(r"(\d{4}-\d{2}-\d{2})", x)
            groups.setdefault(m.group(1) if m else x, []).append(x)
        # 2026-11-06 复查补：改成按日期计数后，「同一天塞了十几个目录」这种凌乱就没人提醒了。
        # 它不该是 warning（不影响回退），但值得一句 info —— 否则新布局会慢慢退化成旧样子。
        crowded = {k: v for k, v in groups.items() if len(v) > BACKUP_SAME_DAY_MAX}
        for k, v in sorted(crowded.items()):
            info("`_backup` 里 %s 有 %d 个目录（建议合并成 `%s/<事项>/`）—— 按日期计数后它们只算一天，"
                 "但根层会越来越长" % (k, len(v), k))
        if len(groups) > BACKUP_MAX_DETAIL:
            oldest = sorted(groups)[:3]
            warn("`_backup` 的日期分组 %d 个（上限 %d）—— 按日期把最早的几组并进 "
                 "`_merged/<月份>/`，并同步 wiki 里的引用路径；最早的是 %s"
                 % (len(groups), BACKUP_MAX_DETAIL, "、".join(oldest)))


# ---------- 全量模式（full）才跑的三项：贵、且属"判断的机械前置" ----------
# 2026-11-06 加。此前 `--daily / --full` 只被写进 json，没有任何分支——
# 「周日语料全量」是文档里的说法，代码里不存在。现在它真的有三项额外检查。

# 2026-11-06 新增（T2）：页面 schema 必填字段。缺了报 error——
# 这是「写错不报错、只静默走偏」的唯一解药（状态缺全角冒号会被判成完成）。
KNOWLEDGE = os.path.join(WIKI, "knowledge")
SCHEMA_SKIP = {"_总表.md"}
# 统计"本轮真的比对了多少项"——用来看检查本身有没有形同虚设
STATS = {"compared": 0, "golden": 0}


def check_page_schema():
    """项目页必须有 状态 / 目标线 / 档案更新 三个字段，且必须是全角冒号。

    只看页面前几行（页头契约区），不做全文搜索——全文搜会把正文里偶然出现的
    「状态：」也算作合格，那是假绿灯。

    2026-11-06 复查：去掉 `fn.startswith(".")` 例外。它当初是为了绕开 `.state.md`，
    代价是**所有点开头的页永远不校验 schema**——这类页面既进采集、又进统计，
    却唯独跳过格式检查，属于"看起来被管、实际没人管"。`.state` 本身是合规的，
    去掉例外后实测仍通过。
    """
    if not os.path.isdir(PROJECTS):
        return
    bad = []
    for fn in sorted(os.listdir(PROJECTS)):
        if not fn.endswith(".md") or fn in SCHEMA_SKIP:
            continue
        t = read(os.path.join(PROJECTS, fn))
        head = "\n".join(t.split("\n")[:8])
        miss = [k for k in ("状态：", "目标线：", "档案更新：") if k not in head]
        if miss:
            bad.append("%s 缺 %s" % (fn[:-3], "、".join(m.rstrip("：") for m in miss)))
    for b in bad:
        err("页面 schema 不全：%s —— 契约见 [[页面契约]] 一之二" % b)


# 领域知识页的必填项：`## 结论` 必须存在且靠前。
# 2026-11-06 复查补：契约一之二的表格写着"缺了报 error、由 check_page_schema() 校验"，
# 而那个函数只遍历 wiki/projects/——**契约在教人写一个没人查的字段**。
# 这里把它真的查起来：缺 `## 结论` 报 error（实测 12 页里 `能力边界` 缺，已补）。
KNOW_HEAD_LINES = 20


def check_knowledge_schema():
    """知识页必须有 `## 结论`，且出现在前 20 行内（结论前置，不是文末总结）。"""
    if not os.path.isdir(KNOWLEDGE):
        return
    bad = []
    for fn in sorted(os.listdir(KNOWLEDGE)):
        if not fn.endswith(".md"):
            continue
        lines = read(os.path.join(KNOWLEDGE, fn)).split("\n")
        hit = next((i for i, s in enumerate(lines) if s.strip() == "## 结论"), None)
        if hit is None:
            bad.append("%s 缺 `## 结论` 节" % fn[:-3])
        elif hit >= KNOW_HEAD_LINES:
            bad.append("%s 的 `## 结论` 在第 %d 行（应在前 %d 行内）"
                       % (fn[:-3], hit + 1, KNOW_HEAD_LINES))
    for b in bad:
        err("知识页 schema 不全：%s —— 契约见 [[页面契约]] 一之二" % b)


ENTRY_PAT = re.compile(r"^\*\*([A-Z]\d+) · ")


KW_MIN = 3


def check_exp_keywords():
    """经验条目必须紧跟一行 `关键词：`（契约一之二的必填项），且词数不少于 KW_MIN。

    2026-11-06 之前这条只写在契约里：表格写着"缺了报 error"、注明由
    check_page_schema() 校验，而那个函数只遍历 wiki/projects/。
    实测 80 条经验里 **0 条**有这行，体检 0 error——契约在教人写一个没人查的字段。
    当天按条补齐 80 条并补上这个检查，以后新增漏写立刻红。

    2026-11-06 二次补（本轮三模块入口整合）：原来只判"有没有这一行"，不判词数，
    于是同一份契约里写着两个互相矛盾的数——开头说「6~8 个」，字段表说「3~6 个」，
    而实测 80 条是 3~7 个（4 个最常见），三个数没有一对得上，且都不报错。
    现在下限 3 进代码（少于 3 个等于没写，搜不到第二个角度），上限不判死
    （多写几个词是好事，为凑数删词反而伤检索），契约按实测统一成「3~8 个」。
    """
    if not os.path.isdir(EXPERIENCE):
        return
    miss, few = [], []
    for fn in sorted(os.listdir(EXPERIENCE)):
        if not fn.endswith(".md"):
            continue
        lines = read(os.path.join(EXPERIENCE, fn)).split("\n")
        for i, ln in enumerate(lines):
            m = ENTRY_PAT.match(ln)
            if not m:
                continue
            nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
            if not nxt.startswith("关键词："):
                miss.append("%s（%s）" % (m.group(1), fn[:-3]))
                continue
            toks = [t for t in re.split(r"[\s`、,，]+", nxt.split("：", 1)[-1]) if t]
            if len(toks) < KW_MIN:
                few.append("%s（%d 个：%s）" % (m.group(1), len(toks), " ".join(toks)))
    if miss:
        err("经验条目缺 `关键词：` 行共 %d 条：%s%s —— 契约见 [[页面契约]] 一之三"
            % (len(miss), "、".join(miss[:6]), " 等" if len(miss) > 6 else ""))
    if few:
        err("经验条目 `关键词：` 少于 %d 个共 %d 条：%s%s —— 词太少等于没写，"
            "grep 不出第二个角度（契约一之三）"
            % (KW_MIN, len(few), "、".join(few[:6]), " 等" if len(few) > 6 else ""))


# 场规（2026-11-08 加）：四层里"只在这一条线成立"的那层，住项目页的 `## 场规` 节。
# 容量按页算（3~8 条），不进经验库的 85 条总量——见 Z 页「容量闸」与 00-铁律 页头的四层表。
COURT_HDR_RE = re.compile(r"^## 场规.*$", re.M)
COURT_PAT = re.compile(r"^\*\*场规 · ", re.M)
COURT_MAX = 8


RULE_COPIES = (
    ("Trae 项目级", os.path.join(ROOT, ".trae", "rules", "kb-guard.md")),
    ("Trae 用户级", os.path.join(os.path.expanduser("~"), ".trae-cn", "user_rules", "kb-guard.md")),
)
# 两档模型（2026-11-08）之后，这些词不再是状态值：它们都并入了「进行中」或「完成」。
RETIRED_STATUS = ("待补充", "待上传", "待收尾", "归档", "废弃", "仅存档", "已弃")


def check_rule_status_copies():
    """规则副本里的状态枚举是否落后于 `kb_status`。

    2026-11-08 加。把六档并成两档时，规则副本里还留着「只能用这六档：… 归档 / 废弃」，
    而 L3 只比 `AGENTS.md` 锚点与代码，**副本一条都不看**——这正是
    [[多agent接入矩阵]] 写过的那句话：「绿灯只证明命令指得到脚本，不证明副本说的还是真话」。
    现在让它至少能看见状态词；只查「讲状态档位」的行，避免把「删除与归档」这类正常表述算进来。
    """
    bad = []
    for name, p in RULE_COPIES:
        if not os.path.exists(p):
            continue
        for i, ln in enumerate(read(p).split("\n"), 1):
            if "状态" not in ln or ("只能" not in ln and "页头" not in ln):
                continue
            hits = [w for w in RETIRED_STATUS if w in ln]
            if hits:
                bad.append("%s:%d（%s）" % (name, i, "、".join(hits)))
    if bad:
        warn("规则副本里的状态枚举落后了：%s —— 两档模型下这些词已并入进行中/完成，"
             "副本要同改（L3 只查 AGENTS 锚点，查不到副本）" % "；".join(bad))


# 复述类副本：**抄了一遍规则**的文件。指路类（只写「见 AGENTS.md」）不进这张表——
# 它们不同步无害，放进来只会逼人维护一个本不需要维护的版本（`页面契约` 一之七）。
# 实测判据：`AGENTS.local.md` 里「只追加」「claim.py」各 0 处，是纯指路，故不在表内。
RESTATED_COPIES = (
    ("Trae 项目级", os.path.join(ROOT, ".trae", "rules", "kb-guard.md")),
    ("Trae 用户级", os.path.join(os.path.expanduser("~"), ".trae-cn", "user_rules", "kb-guard.md")),
)

# (人读的口径, 必须出现, 绝对不能出现, 生效日期, 适用副本；None = 全部)
# 只收「已经改过一次口径、且有副本落后过」的事实，不做全量语义比对——
# 那需要一个真值源，而规则本身就是那个源，再抄一份只会多一个分叉点。
#
# 为什么要有 scope（2026-11-10 加）：同一个文件对不同事实可能是不同角色。
# `Trae 项目级` 是一张 75 行的操作卡，六步/claim/产出两档都抄了，但「新建项目四件事」
# 那节明确写「完整表见库根 AGENTS.md」——它是指路，不是复述。要求它必须含「四件事」
# 就是**误报**，而误报比漏报更坏（会训练人忽略告警）。所以逐条口径单独声明适用范围。
RULE_FACTS = (
    ("raw 只追加", ("只追加",), ("三个目录只读", "raw 目录只读"), "2026-11-09", None),
    ("抢锁走 claim.py", ("claim.py",), (), "2026-11-08", None),
    ("成品分两档", ("杂活",), (), "2026-11-08", None),
    ("_状态.md 是进度的唯一来源", ("_状态.md",), ("详细进度", "进度全在"), "2026-11-08", None),
    ("新建项目四件事", ("四件事",), (), "2026-11-08", None),
)


def check_rule_facts():
    """复述类副本有没有跟上源头：缺新口径 / 还留着旧说法 → warn。

    2026-11-10 加。规则副本停在旧版，里面还写着
    「`raw`、`_source`、`_backup` 三个目录只读」，而源头已改成「`raw` 只追加」
    ——复制出去的规则可能是旧的，**没有任何一处报错**。

    为什么原来的三项都看不见它：L3 只比 `AGENTS.md` 锚点与 `kb_status`；
    `check_rule_status_copies` 只认状态词；`check_retired_phrases` 只扫 `wiki/`。
    副本落后是静默的，除非有人真去比——这个函数就是那个"比"。

    判不了的事：换个说法表达同一条规矩（语义漂移）。那需要读懂，机器做不到；
    这里只能保证「新口径到了」和「这几句旧话没留下」。

    每条口径可带 scope（适用范围）：同一份文件对不同事实可能是不同角色——
    对 A 是复述（必须抄），对 B 只是指路（写「见 AGENTS.md」就够）。
    """
    missing, stale = [], []
    for name, p in RESTATED_COPIES:
        if not os.path.exists(p):
            continue
        body = read(p)
        for fact, must, never, since, scope in RULE_FACTS:
            if scope is not None and name not in scope:
                # 这条事实对该副本是「指路」而非「复述」，不要求抄
                continue
            if not any(w in body for w in must):
                missing.append("%s 缺「%s」（%s 起生效）" % (name, fact, since))
            for w in never:
                if w in body:
                    stale.append("%s 还写「%s」" % (name, w))
    if missing:
        warn("规则副本没跟上新口径：%s —— 照 `AGENTS.md` 同改；指路类副本只要指得到就不用抄"
             % "；".join(missing[:3]))
    if stale:
        warn("规则副本里还留着已作废的说法：%s —— 这是「源头改了、副本没改」，"
             "用户照副本做就是按旧规矩办" % "；".join(stale[:3]))


def check_court_rules():
    """场规只判格式：位置对不对、三段式全不全、单页超没超 8 条。

    判不了「这条是不是真的只在本线成立」——那是判断活（Z 页：机器体检能判格式，
    判不了"这两条其实是同一条"）。所以档位是 info，不进灯色：它提醒，不当闸门。
    """
    if not os.path.isdir(PROJECTS):
        return
    for fn in sorted(os.listdir(PROJECTS)):
        if not fn.endswith(".md"):
            continue
        name = fn[:-3]
        t = read(os.path.join(PROJECTS, fn))
        m = COURT_HDR_RE.search(t)
        if not m:
            continue
        sec = t[m.end():]
        stop = re.search(r"^## ", sec, re.M)
        if stop:
            sec = sec[:stop.start()]
        blocks, cur = [], None
        for line in sec.split("\n"):
            if COURT_PAT.match(line):
                if cur is not None:
                    blocks.append(cur)
                cur = [line]
            elif cur is not None:
                cur.append(line)
        if cur is not None:
            blocks.append(cur)
        if not blocks:
            info("页面「%s」有 `## 场规` 标题但没有条目 —— 补条目，或删掉这个空标题" % name)
            continue
        if len(blocks) > COURT_MAX:
            info("页面「%s」场规 %d 条，超单页上限 %d —— 先提炼上位规则，再考虑拆页"
                 % (name, len(blocks), COURT_MAX))
        for b in blocks:
            head, body = b[0].strip(), "\n".join(b[1:])
            miss = [k for k in ("现象", "根因", "正解") if k not in body]
            if miss:
                info("场规「%s」缺 %s —— 三段式见 [[页面契约]] 一之二" % (head, "、".join(miss)))
    if os.path.isdir(EXPERIENCE):
        bad = [fn[:-3] for fn in sorted(os.listdir(EXPERIENCE))
               if fn.endswith(".md") and COURT_PAT.search(read(os.path.join(EXPERIENCE, fn)))]
        for b in bad:
            warn("场规写在经验目录里：%s —— 场规只住项目页 `## 场规`（层＝载体，见 00-铁律 页头）" % b)


# 会过期的事实页：环境路径 / 接入方式。经验条目不在列——它靠"推翻即改"，不靠日期。
FACT_PAGES = ("环境与资产", "多agent接入矩阵")

def check_fact_expiry():
    """两张事实页必须带 `复核：YYYY-MM`，过了那个月就报警。

    2026-11-06 加。原来这五类字段全是"可选、无人查"，等于没有；
    收敛后只保留这一个带日期的，并且必须有检查——否则它三个月后就是新的空转。
    """
    import datetime
    today = datetime.date.today()
    for stem in FACT_PAGES:
        p = os.path.join(KNOWLEDGE, stem + ".md")
        if not os.path.exists(p):
            warn("事实页不存在：%s —— 复核日期无处可查" % stem)
            continue
        head = "\n".join(read(p).split("\n")[:8])
        m = re.search(r"复核[：:]\s*(\d{4})-(\d{2})", head)
        if not m:
            warn("事实页缺 `复核：YYYY-MM`：%s —— 会过期的页必须写明何时该重看"
                 "（[[页面契约]] 一之三）" % stem)
            continue
        y, mo = int(m.group(1)), int(m.group(2))
        if (today.year, today.month) > (y, mo):
            warn("事实页复核已过期：%s（写的 %04d-%02d，现在 %s）—— 重看过就改日期，"
                 "结论不成立了就标「废弃」" % (stem, y, mo, today.strftime("%Y-%m")))


SKILL_REG = os.path.join(KNOWLEDGE, "技能登记.md")
SKILL_HOME = os.path.join(os.path.expanduser("~"), ".workbuddy", "skills")


def check_skill_registry():
    """技能登记表与真实目录双向比对。

    单向只能查「装了忘登记」，查不出「卸了还留着」——后者会让登记表变成一份
    写着不存在的技能的假清单。
    """
    if not os.path.exists(SKILL_REG) or not os.path.isdir(SKILL_HOME):
        return
    reg = read(SKILL_REG)
    names = set(re.findall(r"^\|\s*\*\*([a-zA-Z0-9_.\-]+)\*\*\s*\|", reg, re.M))
    actual = set()
    for d in os.listdir(SKILL_HOME):
        if os.path.isdir(os.path.join(SKILL_HOME, d)):
            actual.add(d.split("__")[0])
    for n in sorted(actual - names):
        warn("技能未登记：%s —— 往 [[技能登记]] 补一行（写不出触发场景说明不该装）" % n)
    for n in sorted(names - actual):
        warn("技能已卸载但表里还在：%s —— 状态改「停用」，别删行" % n)


GOLDEN = os.path.join(TOOLS, "golden.json")


def check_done_aging(days=60):
    """完成满 60 天的页 → 提示一次，由人决定是否归档。

    为什么用 `档案更新：` 当钟：页上没有"完成日期"字段，而档案更新本身就是"最后一次动它"。
    缺点明写在这里——**改个错别字会重置计时**。所以这条只做提示，不做处置；
    真要判"是不是真的完成了"，看的是状态字段，而状态是人写的。
    """
    import datetime
    import kb_status
    today = datetime.date.today()
    due = []
    if not os.path.isdir(PROJECTS):
        return
    for fn in sorted(os.listdir(PROJECTS)):
        if not fn.endswith(".md") or fn.startswith("_"):
            continue
        md = read(os.path.join(PROJECTS, fn))
        if kb_status.status_of(md)[0] != "完成":
            continue
        m = re.search(r"档案更新[：:]\s*(\d{4})-(\d{2})-(\d{2})", md[:800])
        if not m:
            continue                      # 没日期就不判，不猜
        try:
            d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
        age = (today - d).days
        if age >= days:
            due.append((fn[:-3], age))
    if due:
        info("完成满 %d 天 %d 页（可归档，等你决定）：%s —— 归档=移入 `_archived\\`，"
             "index 那行改「已归档」；不归档就改一下档案更新日，计时重来"
             % (days, len(due), "、".join("%s(%d天)" % x for x in due)))


def check_weekly_inventory():
    """周盘点（仅全量）：项目页状态全表 + 冷藏期满清单，写 `_tools/_weekly_inventory.md`。

    只列不改，不判绿。机器不猜「这个任务完没完」——状态由人每周照表修正；
    冷藏期满的去向（归档／继续／恢复）也由人定。这里只负责「把该看的摆到眼前」。
    """
    try:
        import cold
        text = cold.inventory(60)
    except Exception as exc:          # 盘点失败不能拖垮体检
        warn("周盘点生成失败：%s" % exc)
        return
    body = text.split("| 页 |", 1)
    print("")
    print("== 周盘点：项目页状态（只列不改）==")
    print(("| 页 |" + body[1]) if len(body) > 1 else text)
    missing = text.count("**缺状态**")
    expired = text.count("| 归档／继续冷藏／恢复 |")
    info("周盘点已写 _tools/_weekly_inventory.md（%d 页缺状态，%d 条冷藏期满等你定去向）"
         % (missing, expired))


def check_golden():
    """回归集：给定关键词，应命中指定页。

    防的是「改完 index 结构，搜索悄悄坏了却没人发现」——这类回归不报错，
    只让人以后搜不到东西，而「搜不到」会被误当成「库里没有」。
    """
    if not os.path.exists(GOLDEN):
        return
    try:
        import json
        with open(GOLDEN, encoding="utf-8") as fh:
            cases = json.load(fh)
    except Exception as e:
        warn("golden.json 读不了：%s" % e)
        return
    if not cases:
        warn("golden.json 是空的 —— 回归集等于没有")
        return
    pages = {}
    for base, _, fs in os.walk(WIKI):
        for f in fs:
            if f.endswith(".md"):
                p = os.path.join(base, f)
                pages[os.path.relpath(p, ROOT).replace(os.sep, "/")] = read(p)
    ok = 0
    for c in cases:
        q = (c.get("q") or "").strip()
        exp = (c.get("expect") or "").strip()
        if not q:
            continue
        hit = [p for p, t in pages.items() if q in t]
        if not hit:
            warn("golden 失效（搜不到任何页）：%s" % q)
        elif exp and exp not in hit:
            warn("golden 落点变了：搜「%s」命中 %d 页，但不含 %s" % (q, len(hit), exp))
        else:
            ok += 1
    STATS["golden"] = ok


HEARTBEAT_HOURS = 36


def check_lint_heartbeat(max_hours=HEARTBEAT_HOURS):
    """看门狗自己的心跳：距上一轮体检超过 max_hours 就报。

    2026-11-06 加。库里所有"新鲜度"判据都只在比**文件 mtime**，没有一处比**日历**：
    lint_is_stale 只问"结论比 md 旧吗"，status 只打 ran_at 不打"距今多久"。
    实测 2026-11-04 整天零条记录（不是通过，是根本没跑），而界面上"昨天跑过 / 一周没跑 /
    一个月没跑"长得一模一样——看门狗失联时不能装聋。

    读的是**上一轮**的 _lint_result.json（本轮结论在 main 末尾才写盘），正好用来衡量间隔。
    阈值 36h：日跑间隔约 24h，漏一天变 48h，能被抓住。
    刻意不做成联动点（L10）：联动点个数在 5 处副本上漂过一轮，加一项等于自己挖坑（同 G15）。
    """
    import datetime
    try:
        import kb_core
        lint = kb_core.load_lint()
    except Exception as e:
        warn("心跳检查跳过（读不到体检结论）：%s" % e)
        return None
    if not lint:
        warn("从未跑过体检（_lint_result.json 不存在或 schema 不符）—— 别把「没检查」当成「没问题」")
        return None
    try:
        age_h = (datetime.datetime.now().timestamp() - float(lint.get("ran_ts", 0))) / 3600.0
    except Exception:
        return None
    if age_h > max_hours:
        warn("距上次体检 %.0f 小时（上限 %d）—— 上一轮 %s（%s）。定时任务可能没跑，"
             "先确认它是失败还是根本没触发" % (age_h, max_hours, lint.get("ran_at", "?"),
                                                lint.get("mode", "?")))
    return age_h


def check_number_drift():
    """跨页数字必须等于实测：index 抬头、项目区标题、自述页构成段三处。

    这是每轮人工体检 ①② 里唯一能机械化的部分。「同一个数写在三处、改一处忘两处」
    在本库真实发生过多次（2026-11-06 一天就修了 4 处）。人工靠 grep，机器靠算。

    全部按 warn 报：数字口径是判断活（有的数该写成时点值），机器只负责指出"对不上"，
    不替人决定该改成哪个数。
    """
    import kb_core

    pages = kb_core.collect_pages()
    n_proj = len([p for p in pages if p["g"] == "projects"])
    n_know = len([p for p in pages if p["g"] == "knowledge"])
    n_exp_pages = len([p for p in pages if p["g"] == "experience"])
    n_line = len(kb_core.parse_lines())
    wiki_md = 0
    for base, _, fs in os.walk(WIKI):
        wiki_md += len([f for f in fs if f.endswith(".md")])
    exp_total = 0
    if os.path.isdir(EXPERIENCE):
        for fn in sorted(os.listdir(EXPERIENCE)):
            if fn.endswith(".md"):
                exp_total += len(EXP_PAT.findall(read(os.path.join(EXPERIENCE, fn))))

    def cmp(where, claim, actual):
        # 正则组拿到的是字符串，实测是 int——不转就永远「对不上」（2026-11-06 首跑踩到：
        # 写的 25、实测 25、照样报不一致）
        try:
            claim_n = int(str(claim).strip())
        except ValueError:
            return
        STATS["compared"] += 1
        if claim_n != actual:
            warn("数字对不上（%s）：写的 %s，实测 %d —— 见本库「同一事实只留一个源头」"
                 % (where, claim, actual))

    if os.path.exists(INDEX):
        idx = read(INDEX)
        m = re.search(r"项目\s*(\d+)\s*个档案\s*/\s*(\d+)\s*条目标线", idx)
        if m:
            cmp("index 抬头·档案数", m.group(1), n_proj)
            cmp("index 抬头·目标线数", m.group(2), n_line)
        else:
            warn("index 抬头找不到「项目 N 个档案 / N 条目标线」——这项数字无从校验")
        m = re.search(r"经验\s*(\d+)\s*类\s*(\d+)\s*条", idx)
        if m:
            cmp("index 抬头·经验条数", m.group(2), exp_total)
        m = re.search(r"##\s*项目（\s*(\d+)\s*条目标线\s*/\s*(\d+)\s*个档案", idx)
        if m:
            cmp("index 项目区标题·线数", m.group(1), n_line)
            cmp("index 项目区标题·档案数", m.group(2), n_proj)

    # 项目页若写死「N 个档案 / N 个 md」，也可以在这里比对；本模板不预置自述页，
    # 需要时按同样的 cmp() 写法加。


# 第三方顶层模块 → PyPI 包名。只登记"真的用到"的那几个，不做通用推断：
# 推断错一次，这条检查就会变成噪音，而噪音会被忽略，比没有更糟。
THIRD_PARTY = {
    "PIL": "pillow",
    "pythoncom": "pywin32",
    "pywintypes": "pywin32",
    "win32com": "pywin32",
    "win32con": "pywin32",
    "win32gui": "pywin32",
    "win32ui": "pywin32",
}
REQ_FILE = os.path.join(TOOLS, "requirements.txt")


def check_deps():
    """第三方依赖必须有清单，且清单要盖住代码里真实的 import。

    2026-11-06 加（full 模式）。此前全库没有 requirements / setup / pyproject：
    4 个脚本依赖 pillow 与 pywin32，换台机器 clone 下来直接 ImportError，
    而报错发生在 `import pythoncom` 那一行，跟"知识库坏了"看起来毫无关系。
    """
    pkgs, files = set(), []
    for d in (TOOLS, kb_core.WORKBENCH):
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".py"):
                files.append(os.path.join(d, fn))
    for p in files:
        for m in re.finditer(r"(?m)^\s*(?:import|from)\s+([A-Za-z_]\w*)", read(p)):
            top = m.group(1)
            if top in THIRD_PARTY:
                pkgs.add(THIRD_PARTY[top])

    if not pkgs:
        return
    if not os.path.exists(REQ_FILE):
        warn("缺依赖清单：%d 个脚本用到 %s，但 _tools/requirements.txt 不存在"
             % (len(files), "、".join(sorted(pkgs))))
        return
    got = read(REQ_FILE).lower()
    miss = sorted(p for p in pkgs if p.lower() not in got)
    if miss:
        warn("依赖清单没盖住实际 import：%s —— 补进 _tools/requirements.txt" % "、".join(miss))


def check_git_dirty():
    """有未提交改动就提醒（full 模式）。

    规则层写「git 只在 kb.py all 通过后 commit」，但没有任何东西提醒「该提交了」。
    2026-11-06 实测工作区挂着 9 份未提交改动，只有人主动 `git status` 才看得见——
    版本库和库内容静默脱节，回退时才发现上次 commit 是几天前。
    """
    if not os.path.isdir(os.path.join(ROOT, ".git")):
        return
    try:
        r = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=30)
    except Exception as exc:
        warn("git 状态取不到（%s）—— 跳过未提交改动检查" % exc)
        return
    n = len([x for x in (r.stdout or "").splitlines() if x.strip()])
    if n:
        warn("工作区有 %d 份未提交改动 —— kb.py all 已通过就提交"
             "（Trae 走 _tools/tie_git_sync.py，其余 `git add -A && git commit`）" % n)


# ---------- 联动校验：三模块是否还对同一件事说同一句话 ----------
# 2026-11-06 三模块整合新增。清单正文见 wiki\knowledge\三模块整合体系.md，
# 这里每一项都对应那份清单里的一个 L 编号——改清单必须同步改这里，否则清单就是空话。
#
# 为什么必须做成代码检查：AGENTS.md 里「结论要落到页上」这条规则写了很久，而它先后
# 换过两次载体——先是 `query` 记录（全库只写过 1 条），2026-11-07 起是项目页定版记录。
# 教训不在"用哪个载体"，而在**没有机器判据的约定就等于没写**。

def _anchor(text, key):
    """取 AGENTS.md 里的机器可读锚点：<!-- kb:key --> 值 <!-- /kb:key -->"""
    m = re.search(r"<!--\s*kb:%s\s*-->(.*?)<!--\s*/kb:%s\s*-->"
                  % (re.escape(key), re.escape(key)), text, re.S)
    return " ".join(m.group(1).split()) if m else None


def link_pt(pid, name, ok, detail, level="error"):
    LINKAGE.append({"id": pid, "name": name, "ok": bool(ok), "detail": detail})
    if ok:
        return
    msg = "联动 %s「%s」不一致 —— %s" % (pid, name, detail)
    if level == "error":
        err(msg)
    else:
        warn(msg)


def _adr_blocks(text):
    """把连续的 `>` 引用行切成块。页头那个 `> 状态：…` 也是一块，靠有无「定版：」筛掉。"""
    blocks, cur = [], []
    for line in text.splitlines():
        if line.startswith(">"):
            cur.append(line)
        elif cur:
            blocks.append(cur)
            cur = []
    if cur:
        blocks.append(cur)
    return blocks


ADR_DATE = re.compile(r"^>\s*定版[：:]\s*(\d{4}-\d{2}-\d{2})")


def check_decision_records():
    """定版记录（ADR）格式校验 —— 2026-11-07 起代替 check_query_archival。

    为什么换：`query` 类型全库只写过 1 条，而「被否方案 + 为什么否」这类信息，
    页面契约一之五早就指定了归属（项目页 ADR 的 `已否` 行）。两个机制存同一类信息，
    加上 fix 正文也会顺手写依据，等于同一事实三处可写——正是本库禁止的多副本。
    所以 query 下线，判据落到 ADR 上，只查机器能判的三件事：

    1. `> 已否：` 必须带 `——` 和成句的理由（契约一之五：不许写"考虑过但不合适"）
    2. 有 `> 取代：` 就必须同块有 `> 定版：`，否则是悬空取代（指向一个没记录的版本）
    3. 有 `> 已否：` 就必须同块有 `> 定版：`——L9 靠定版日期判「在动」，
       孤立的已否没有时间锚

    另外保留历史 query 的「落到哪」核对：类型虽停用，那 1 条仍在 log 里被读到，
    落点失效就是假归档（记了 log 但页没落地），比不记更坏。
    """
    import glob
    import kb_core

    # ---- 定版记录格式（只扫项目页）----
    # 为什么只扫 projects：契约一之五规定 ADR 挂在**项目页**页头下。扫全 wiki 会踩一个
    # 现成的坑——`页面契约` 自己就有一个 ```markdown 示例块，里面写着
    # `> 定版：2026-11-07 v3 —— …`，全库扫描会把**文档里的示例当成一条真记录**，
    # 于是 L9 被示例喂成假绿（2026-11-07 首跑就是这样，自测 J 当场抓出来）。
    # 收窄到项目页既符合契约，也自然躲开代码块。
    bad = []
    for p in sorted(glob.glob(os.path.join(ROOT, "wiki", "projects", "*.md"))):
        rel = os.path.relpath(p, ROOT).replace("\\", "/")
        for blk in _adr_blocks(read(p)):
            has_dec = any(ADR_DATE.match(x) for x in blk)
            has_no = any(re.match(r"^>\s*已否[：:]", x) for x in blk)
            for x in blk:
                if re.match(r"^>\s*已否[：:]", x):
                    reason = x.split("——")[-1].strip() if "——" in x else ""
                    if len(reason) < 8:
                        bad.append("%s「已否」缺具体否决理由（要 `——` + 为什么否）" % rel)
                if re.match(r"^>\s*取代[：:]", x) and not has_dec:
                    bad.append("%s 有「取代」却无「定版」—— 悬空取代" % rel)
            if has_no and not has_dec:
                bad.append("%s 有「已否」却无「定版：YYYY-MM-DD」—— L9 拿不到时间锚" % rel)
    if bad:
        warn("定版记录不合规：" + "；".join(bad[:3]))

    # ---- 历史 query 的落点核对（类型已停用，但仍要保证没变成假归档）----
    if not os.path.exists(LOG):
        return
    # 轮转后「历史 query」在 log/YYYY-MM.md 里，只读 log.md 会判成"从没归档过"。
    text = kb_core.all_log_text()
    pat = re.compile(r"^## \[(\d{4}-\d{2}-\d{2})\] (\w+) \| (.+)$", re.M)
    hits = list(pat.finditer(text))
    entries = []
    for i, m in enumerate(hits):
        end = hits[i + 1].start() if i + 1 < len(hits) else len(text)
        entries.append((m.group(1), m.group(2), m.group(3), text[m.start():end]))

    ghost = []
    for d, kind, title, body in entries:
        if kind != "query":
            continue
        m = re.search(r"\*\*落到哪\*\*[：:]\s*(.+)", body)
        paths = re.findall(r"`([^`]+?\.md)`", m.group(1)) if m else []
        if not paths:
            ghost.append("%s「%s」缺「**落到哪**：`路径.md`」" % (d, title[:18]))
            continue
        miss = []
        for p in paths:
            rel = p.replace("\\", "/")
            if rel.startswith("./"):
                rel = rel[2:]
            if not os.path.exists(os.path.join(ROOT, rel)):
                miss.append(p)
        if miss:
            ghost.append("%s「%s」指向的页不存在：%s" % (d, title[:18], "、".join(miss)))
    if ghost:
        warn("历史 query 假归档（记了 log 但页没落地）：" + "；".join(ghost[:3]))

    # 停用之后又出现新的 query → 拦。类型留在 LOG_TYPES 里是为了读历史，
    # 代价就是"新写的也照收"，这层兼容必须有一条判据兜住。
    late = [d for d, kind, _, _ in entries if kind == "query" and d > QUERY_RETIRED]
    if late:
        warn("query 已于 %s 停用，却出现 %d 条新记录（%s）—— 取舍请写进项目页 "
             "`> 定版：` / `> 已否：`（见 [[页面契约]] 一之五）"
             % (QUERY_RETIRED, len(late), "、".join(late[:3])))


def check_linkage():
    import glob
    import kb_core
    import kb_status

    pages = kb_core.collect_pages()
    proj_pages = [p for p in pages if p["g"] == "projects"]
    lines = kb_core.parse_lines()
    line_names = [l["name"] for l in lines]

    # L1 每个项目页的「目标线」必须真的存在于 index.md 项目区，角色也必须在枚举内
    # 角色野了不会报错，只会让那页在导航里排到最后——2026-11-06 的 .state.md
    # 就写着「工具残留」，一直静默排在 25 个档案的末尾。
    miss = ["%s→%s" % (p["key"], p["line"]) for p in proj_pages
            if p["line"] and p["line"] not in line_names]
    bad_role = ["%s→%s" % (p["key"], p["role"]) for p in proj_pages
                if p["role"] and p["role"] not in kb_core.ROLE_ORDER]
    if miss:
        link_pt("L1a", "项目页目标线都在 index 里", False,
                "这些页的线名不在 index：%s" % "、".join(miss[:4]))
    elif bad_role:
        link_pt("L1b", "项目页角色都在枚举内", False,
                "角色应为 %s：%s" % ("/".join(kb_core.ROLE_ORDER), "、".join(bad_role[:4])))
    else:
        link_pt("L1", "项目页目标线与角色都合法", True,
                "%d 条线 / %d 个项目页全部命中" % (len(line_names), len(proj_pages)))

    # L2 index 每条线至少挂一个档案页（否则那一行是空指针）
    empty = [l["name"] for l in lines
             if not any(p["line"] == l["name"] for p in proj_pages)]
    link_pt("L2", "index 每条线都有档案页", not empty,
            "%d 条线均有页" % len(line_names) if not empty else "空线：%s" % "、".join(empty),
            level="warn")

    at = read(AGENTS) if os.path.exists(AGENTS) else ""

    # L3 状态枚举：AGENTS.md 写的七个词 == kb_status.STATUS_ENUM
    a = _anchor(at, "status-enum")
    if a is None:
        warn("AGENTS.md 缺少 <!-- kb:status-enum --> 锚点 —— 状态枚举无法与代码比对")
    else:
        got = [x.strip() for x in a.split("/") if x.strip()]
        want = list(kb_status.STATUS_ENUM)
        link_pt("L3", "AGENTS.md 状态枚举 == kb_status", got == want,
                "一致（%s）" % "/".join(want) if got == want
                else "文档写 %s，代码是 %s" % ("/".join(got), "/".join(want)))

    # L4 经验阈值：AGENTS.md 锚点 + Z 页容量闸那一行，两处都 == check_kb 的三个常量。
    # 2026-11-06 复查补 Z 页：它是同一组数字的第三份副本，原来只靠人守「改阈值同改本页」，
    # 没有机器判据。认的是容量闸那一行的三个 `N 条`，不是全文找数字——全文找会撞上
    # 「首次蒸馏 80 → 75」这类历史记录。
    a = _anchor(at, "exp-threshold")
    want = [str(EXP_MAX), str(EXP_HARD), str(EXP_CLASS_MAX)]
    zgot = []
    zp = os.path.join(EXPERIENCE, "Z-维护机制.md")
    if os.path.exists(zp):
        for ln in read(zp).split("\n"):
            if "提示蒸馏（WARN" in ln:
                zgot = re.findall(r"(\d+)\s*条", ln)[:3]
                break
        if not zgot:
            warn("Z-维护机制 里找不到容量闸那一行（含「提示蒸馏（WARN」）—— "
                 "80/85/15 这处副本没有被比对")
    else:
        warn("Z-维护机制 不存在 —— 经验阈值副本无从比对")
    if a is None:
        warn("AGENTS.md 缺少 <!-- kb:exp-threshold --> 锚点 —— 经验阈值无法与代码比对")
    else:
        got = [x.strip() for x in a.split("/") if x.strip()]
        ok = (got == want) and (not zgot or zgot == want)
        if got != want:
            detail = "AGENTS.md 写 %s，代码是 %s" % ("/".join(got), "/".join(want))
        elif zgot and zgot != want:
            detail = "Z-维护机制 写 %s，代码是 %s" % ("/".join(zgot), "/".join(want))
        else:
            detail = "一致（%s，锚点与 Z 页两处）" % "/".join(want)
        link_pt("L4", "经验阈值文档与代码一致（锚点 + Z 页）", ok, detail)

    # L5 工作台内嵌的页数 == 实际页数（产物是一份快照，快照得跟得上库）
    if not os.path.exists(CYBER):
        link_pt("L5", "工作台内嵌页数 == 实际页数", False, "赛博工作台不存在")
    else:
        m = re.search(r'"built":\s*"([^"]+)"\s*,\s*"total":\s*(\d+)', read(CYBER))
        if not m:
            link_pt("L5", "工作台内嵌页数 == 实际页数", False,
                    "工作台里找不到内嵌数据块，可能是模板被改坏")
        else:
            link_pt("L5", "工作台内嵌页数 == 实际页数", int(m.group(2)) == len(pages),
                    "工作台 %d / 实际 %d（生成于 %s）" % (int(m.group(2)), len(pages), m.group(1)),
                    level="warn")

    # L6 体检结论可读且结构有效。
    # 2026-11-06 改语义：原来判「上一轮结论比 md 新」，结果**每轮必响**——本轮体检
    # 一开始，上一轮结论当然比刚改过的 md 旧，而它马上就会被本轮覆盖。一条永远为真的
    # 检查比没有检查更糟：它会训练人忽略 warning。
    # 「结论是否过期」换个地方呈现：kb.py status 与工作台 LINT 面板的「已过期」标记，
    # 那两处是人主动去看时才有意义，不适合每轮报警。
    lint = kb_core.load_lint()
    if lint is None:
        link_pt("L6", "体检结论可读", False,
                "还没有 _lint_result.json —— 工作台会显示「未检测」", level="warn")
    else:
        link_pt("L6", "体检结论可读且结构有效", True,
                "上一轮 %s（%s）覆盖 %d 页" % (
                    lint.get("ran_at", "?"), lint.get("mode", "?"), lint.get("pages", 0)))

    # L7 收尾入口唯一：规则层必须指向 kb.py，而不是并列的两条 python 命令
    # 判据用 `kb.py all` 整串 + 前面不能是 \w（否则 `check_kb.py` 会被误当成入口——
    # 这个误判第一次跑就出现过：L7 显示通过，实际 AGENTS.md 一个字都没改）
    has_entry = bool(re.search(r"(?<![\w])kb\.py\s+all", at))
    link_pt("L7", "规则层只用 kb.py 单一入口", has_entry,
            "AGENTS.md 已指向 `kb.py all`" if has_entry
            else "AGENTS.md 仍是两条并列命令，三模块没有共同入口", level="warn")

    # L8 界面文案无下线残留（浅色工作台 2026-11-06 已下线，文案还在就是骗人）
    js_path = os.path.join(kb_core.WORKBENCH, "_neon.js")
    if os.path.exists(js_path):
        js = read(js_path)
        ghost = [w for w in ("两个工作台", "收尾三步", "都显示同一结果") if w in js]
        link_pt("L8", "工作台文案无下线残留", not ghost,
                "无残留" if not ghost else "还在说已不存在的对象：%s" % "、".join(ghost),
                level="warn")

    # L9 定版记录在动（2026-11-07 由「query 归档在动」改判）。
    # 换判据的原因不是 query 用得少，而是原判据**结构性失效**：窗口 14 天，只要历史上
    # 有一条就靠它续绿——「靠旧记录续绿的检查」比没有检查更坏，它让人以为这环节在转。
    # query 类型同日下线（全库 1 条），取舍改由项目页 ADR 承担，判据跟着落到
    # `> 定版：YYYY-MM-DD` 的最近日期上。
    # 窗口 90 天而不是 14：定版是低频动作，一次定版管一个版本，两周一次不现实；
    # 而 90 天一条都没有，说明要么没做决策、要么决策没记，两种都该被人看见。
    import datetime as _dt
    newest_dec = None
    # 只认项目页：`页面契约` 里有个 ```markdown 示例块也写着 `> 定版：`，
    # 全库扫描会把它当成一条真记录，L9 从此靠**文档示例**续绿。
    for p in sorted(glob.glob(os.path.join(ROOT, "wiki", "projects", "*.md"))):
        for m in re.finditer(r"(?m)^>\s*定版[：:]\s*(\d{4}-\d{2}-\d{2})", read(p)):
            if newest_dec is None or m.group(1) > newest_dec:
                newest_dec = m.group(1)
    if newest_dec is None:
        link_pt("L9", "定版记录在动", False,
                "全库没有一条 `> 定版：YYYY-MM-DD` —— 取舍只写在 log 里，三个月后查不动",
                level="warn")
    else:
        days = (_dt.date.today() - _dt.date(*[int(x) for x in newest_dec.split("-")])).days
        link_pt("L9", "定版记录在动", days <= 90,
                "最近一条定版记录 %s（%d 天前）" % (newest_dec, days)
                if days <= 90 else
                "最近一条定版记录是 %s（%d 天前）—— 中间做的取舍都没落到页上" % (newest_dec, days),
                level="warn")

    # 界面文案里写死的「N 项联动」必须等于实际联动点数。
    # 2026-11-06 加：体检面板一处写「八项联动校验」、另一处写「九项联动点」，
    # 同一块面板自己打自己，而 L8 只认三句固定短语（两个工作台 / 收尾三步 / 都显示同一结果），
    # 抓不到这种数字漂移。这就是「写死的数会过期」的第二个现场。
    if os.path.exists(js_path) and LINKAGE:
        cn = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
        for m in re.finditer(r"([一二两三四五六七八九十]+)\s*项联动", read(js_path)):
            num = cn.get(m.group(1))
            if num is not None and num != len(LINKAGE):
                warn("界面文案写「%s项联动」，实际 %d 项 —— 别把数写进文案，用 L.linkage.length"
                     % (m.group(1), len(LINKAGE)))


MODE = "manual"


def write_lint(info):
    """把本轮体检结论落盘，工作台读它显示。写盘失败不能连带体检失败。"""
    import datetime
    import kb_core
    now = datetime.datetime.now()
    payload = {
        "ran_at": now.strftime("%Y-%m-%d %H:%M"),
        "ran_ts": now.timestamp(),
        "mode": MODE,
        "ok": not errors,
        "errors": errors,
        "warns": warns,
        "infos": infos,
        "linkage": LINKAGE,
        "pages": len(kb_core.collect_pages()),
        "index": {"lines": info[0], "bytes": info[1]} if info else {},
    }
    try:
        kb_core.write_lint(payload)
        print("  已写：%s" % os.path.relpath(kb_core.LINT_JSON, ROOT))
    except Exception as exc:
        warn("体检结论写盘失败（工作台会显示「未检测」）：%s" % exc)


def main():
    global MODE
    if "--mode" in sys.argv:
        i = sys.argv.index("--mode")
        if i + 1 < len(sys.argv):
            MODE = sys.argv[i + 1]
    print("体检：%s" % ROOT)
    info = check_index()
    check_log()
    check_decision_records()
    name_map = build_name_map()
    check_wikilinks(name_map)
    check_project_pages()
    check_experience()
    check_ironlaw()
    check_project_coverage()
    check_orphans()
    check_instruction_size()
    check_backup()
    check_backup_refs()
    check_cyber()
    check_links_state()
    # 2026-11-06 新增三项：schema / 技能双向 / 回归集
    check_page_schema()
    check_knowledge_schema()
    check_status_vocab()
    check_rule_status_copies()
    check_rule_facts()
    check_retired_phrases()
    check_ingest_backlog()
    check_exp_keywords()
    check_court_rules()
    check_fact_expiry()
    check_skill_registry()
    check_golden()
    check_lint_heartbeat()
    # 跨页数字一致性 2026-11-08 从"全量三项"挪到每日：它是复发最多的一类
    # （index 抬头 79→80→83→80→77，几乎每轮都差点漏改），而成本只是几个正则。
    # 贵的另两项（依赖清单 / 未提交改动）仍留在全量。
    check_number_drift()
    check_done_aging()
    # 归零告警：本轮一次数字都没比对，说明那套跨页校验已经形同虚设
    # （三处都不写数字了，检查就会静默跳过——「检查悄悄失效」比报错危险）
    if STATS["compared"] == 0:
        warn("本轮没有任何数字被比对 —— 跨页数字校验形同虚设，"
             "要么在 index/自述页写回一个时点值，要么承认这项检查该退役")
    # 全量两项：贵、且是"判断的机械前置"，平日轻量轮不跑
    if MODE == "full":
        check_deps()
        check_git_dirty()
        # 周盘点：项目页状态全表 + 冷藏期满（用户每周照表修正 / 定去向）
        check_weekly_inventory()
        if STATS["golden"] == 0:
            warn("golden 回归集本轮 0 条通过或未建 —— 建几条例句，否则改结构时无回归保护")
    check_linkage()

    for i in infos:
        print("  [INFO] %s" % i)
    for w in warns:
        print("  [WARN] %s" % w)
    for e in errors:
        print("  [ERR ] %s" % e)

    if info:
        print("  index.md：%d 行 / %d 字节（上限 %d 行 / %d 字节）" % (info[0], info[1], INDEX_MAX_LINES, INDEX_MAX_BYTES))

    bad_link = [x for x in LINKAGE if not x["ok"]]
    print("  联动点：%d/%d 通过%s" % (
        len(LINKAGE) - len(bad_link), len(LINKAGE),
        ("（未通过：" + "、".join("%s %s" % (x["id"], x["name"]) for x in bad_link) + "）") if bad_link else ""))
    print("  模式：%s%s" % (MODE, "（额外含依赖清单 / 未提交改动；跨页数字每日都跑）" if MODE == "full" else ""))
    print("结果：%d 个 error / %d 个 warning（另有 %d 条提示，不计入判绿）"
          % (len(errors), len(warns), len(infos)))

    write_lint(info)

    if errors:
        print("未通过。")
        return 1
    print("通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
