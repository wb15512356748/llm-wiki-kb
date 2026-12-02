# -*- coding: utf-8 -*-
"""赛博工作台的数据采集层（2026-11-05 从 build_cyber.py 拆出）。

职责范围（2026-11-06 更正）：
  - 只读知识库 md，产出 DATA / plain / _ordered / GROUPS 等结构
  - **含 md → HTML 的转换**（`md_to_html`）。原文档写「不做任何渲染」是不准确的：
    分组与 wikilink 目标本身就是渲染的副产物，硬拆出去会让两边都要遍历同一份 md，
    得不偿失。渲染的**组装与写盘**仍在 build_cyber.py。
  - 不产 toc。目录由前端从 DOM 里的 h2/h3 现抓现建（2026-11-06 删掉了这边的死计算，
    详见 `md_to_html` 的说明）。
  - 不写任何文件。所有产物由 build_cyber.py 落盘。

拆分原因：旧「赛博终端版」下线后，霓虹版成为唯一工作台，
但它的数据采集逻辑仍复用这一段，故下沉为独立模块，避免整份旧模板留下来
导致「两个美化版」再次分叉。
"""
import os, io, re, json, html, datetime, sys

# 2026-11-06 三模块整合：路径、页面清单、目标线解析、状态口径、体检结论
# 全部改从 kb_core 取。本文件只负责 **md → HTML 的转换** 和界面用的数据整形。
# 整合前这里自带一份 collect()、一份 LINE_ORDER、一份状态映射——三份都在往下分叉：
# LINE_ORDER 写死 9 条线（index 加线要手改两处，漏改就掉进「未分组」），
# 状态映射则和体检侧的枚举对不上。现在它们是三个模块共用的一项。
# 路径自备，不依赖调用方先 insert —— 单独 import 本文件也要能跑。
# 按本文件位置推：`<库根>\产出\知识库工作台美化\_cyber_data.py` → 上两级是库根。
_HERE = os.path.dirname(os.path.abspath(__file__))
_KB = os.path.dirname(os.path.dirname(_HERE))
if os.path.join(_KB, "_tools") not in sys.path:
    sys.path.insert(0, os.path.join(_KB, "_tools"))
from kb_core import (  # noqa: E402
    GROUPS, PRETTY, ROOT, TOOLS, WIKI,
    collect_pages, line_of, load_lint, lint_is_stale, name_map, newest_mtime,
    parse_lines, plain, read, status_of, TONE,
)

KB = ROOT
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "赛博工作台.html")


def esc(s):
    return html.escape(s, quote=False)


# ---------- 页面清单：改由 kb_core 采集（唯一实现） ----------
# 2026-11-06：PAGES / WMAP / WID 原来是 import 时就算好的（`import _cyber_data`
# 等于跑一遍全库采集 + 建双链索引）。后果有两个：想单测 `md_to_html` 得先付采集成本；
# 任何 `import` 都可能因为一个坏页面而整体失败。现在只留空壳，由 `build()` 填。
PAGES = []
WMAP = {}
WID = {"index": "system/index"}


def wikilink(m):
    target = m.group(1).strip()
    alias = (m.group(2) or target).strip()
    pid = WID.get(target)
    if pid:
        href = html.escape(pid, quote=True)
        return '<a class="wl" href="#%s">%s</a>' % (href, esc(alias))
    return '<span class="dead">[[%s]]</span>' % esc(alias)


SAFE_SCHEMES = ("http://", "https://", "mailto:")
SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*:")
DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")


def _attr(value):
    """属性值统一走这里：先还原实体，再按属性规则转义（含引号）。

    2026-11-06 安全修：`inline()` 一开始就对整行 `esc()`，而 esc 用的是
    `html.escape(quote=False)`——**不转义引号**。于是 href 里只要出现一个 `"`，
    拼进 `href="..."` 就会被截断成新属性：
        `[锚](#x"onclick=alert(1))` → `<a href="#x"onclick=alert(1">`
    链接文本里的引号在文本节点无害，进了属性就是注入点。所以属性值必须
    单独、按 quote=True 转义；先 unescape 是防止 `&amp;` 被二次转义成 `&amp;amp;`。
    """
    return html.escape(html.unescape(value), quote=True)


def mdlink(m):
    """`[文本](目标)` → 链接。库内 md 相对链接改指工作台页面，外链保持新窗口。

    2026-11-06 链接修复：旧版把所有 md 链接原样输出 `href="AGENTS.md"`，
    单文件工作台是 file:// 打开的，点下去浏览器去找同目录的 AGENTS.md —— 那里没有，
    于是落到浏览器的「无法访问此页面」。命中 WID 的转为 `#页面id`，其余保持原样。

    2026-11-06 安全修（同一函数）：原来允许 `data:`，且所有 href 原样输出。
    实测 `[x](javascript:alert(1))` 会变成可点的 `javascript:` 链接，
    `data:text/html;base64,...` 同样放行——知识库正文来自第三方资料，
    不该有"点一下就执行代码"的入口。现在改成协议白名单：
    只放行 `#锚点` / http / https / mailto 与**无协议的相对路径**；
    其余带协议的（javascript / data / file / vbscript …）一律降级成纯文字。
    """
    text, href = m.group(1), m.group(2).strip()
    raw = html.unescape(href)
    if raw.startswith("#"):
        return '<a href="%s">%s</a>' % (_attr(raw), text)
    if raw.lower().startswith(SAFE_SCHEMES):
        return '<a href="%s" target="_blank" rel="noopener">%s</a>' % (_attr(raw), text)
    # 盘符路径（C:\…）不是协议，按普通相对/绝对路径处理，别误判成 scheme
    if SCHEME_RE.match(raw) and not DRIVE_RE.match(raw):
        return '<span class="dead" title="已拦截非 http(s) 链接">%s</span>' % text
    stem = os.path.splitext(os.path.basename(raw))[0]
    pid = WID.get(stem)
    if pid:
        return '<a class="wl" href="#%s">%s</a>' % (html.escape(pid, quote=True), text)
    return '<a href="%s" target="_blank" rel="noopener">%s</a>' % (_attr(raw), text)


def inline(s):
    # 2026-11-06 链接修复：先把 `代码` 抽成占位符，最后再回填。
    # 旧版先渲染 <code>，接着的链接正则照样扫过 code 内部，于是 log.md 里
    # 当作示例写的 `[文字](url)` 被转成真链接，页面里出现一个 href="url" 的死链。
    s = esc(s)
    codes = []

    def _stash(m):
        codes.append(m.group(1))
        return "\x00%d\x00" % (len(codes) - 1)

    s = re.sub(r"`([^`]+)`", _stash, s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\*\w])\*([^*\n]+)\*(?![\*\w])", r"<em>\1</em>", s)
    s = re.sub(r"\[\[([^\]\|]+)(?:\|([^\]]+))?\]\]", wikilink, s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", mdlink, s)
    s = re.sub(r"\x00(\d+)\x00", lambda m: "<code>%s</code>" % codes[int(m.group(1))], s)
    return s


RE_LIST = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")


def render_list(items):
    """items: [(indent, kind, text)] → 支持一层嵌套的 ul/ol。"""
    out, stack = [], []  # stack: [(indent, tag)]
    for ind, kind, txt in items:
        tag = "ul" if kind == "-" else "ol"
        if not stack:
            out.append("<%s>" % tag)
            stack.append((ind, tag))
        else:
            if ind > stack[-1][0]:
                out.append("<%s>" % tag)
                stack.append((ind, tag))
            else:
                while len(stack) > 1 and ind < stack[-1][0]:
                    out.append("</li></%s>" % stack.pop()[1])
                if stack[-1][1] != tag:
                    out.append("</li></%s>" % stack.pop()[1])
                    out.append("<%s>" % tag)
                    stack.append((ind, tag))
                else:
                    out.append("</li>")
        m = re.match(r"^\[([ xX])\]\s+(.*)$", txt)
        if m:
            chk = " checked" if m.group(1).lower() == "x" else ""
            out.append('<li class="task"><input type="checkbox" disabled%s><span>%s</span>'
                       % (chk, inline(m.group(2))))
        else:
            out.append("<li>%s" % inline(txt))
    while stack:
        out.append("</li></%s>" % stack.pop()[1])
    return "".join(out)


def md_to_html(md, top=True):
    """md → 正文 HTML。**只产 HTML，不产 toc。**

    2026-11-06 修：原来这里顺带收集一份 toc（[{"lv","t","id"}]）、并给每个 h2/h3 写 id="s1..sN"，
    但 `build_cyber` 的页面适配层从来没把 `c` 传进 payload，前端 `renderToc()` 是**从 DOM 里
    抓 `#docBody h2/h3` 重新生成**目录、并把 id 改写成 `heading-N` 的。
    也就是说：Python 这边算的 toc 和写的 id 全是死计算——50 页每页白跑一遍。
    两头都保留，只会让下一个人以为数据契约里有 toc。
    """
    lines = md.split("\n")
    out = []
    i, n = 0, len(lines)
    h1_skipped = False

    while i < n:
        raw = lines[i]
        s = raw.rstrip()

        # 代码块
        if s.startswith("```"):
            buf = []
            i += 1
            while i < n and not lines[i].startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            out.append("<pre><code>%s</code></pre>" % esc("\n".join(buf)))
            continue

        # 空行
        if not s.strip():
            i += 1
            continue

        # 分隔线
        if re.fullmatch(r"\s*([-*_])\s*(\1\s*){2,}", s):
            out.append("<hr>")
            i += 1
            continue

        # 表格
        if s.lstrip().startswith("|"):
            rows = []
            while i < n and lines[i].lstrip().startswith("|"):
                rows.append(lines[i].strip())
                i += 1
            cells = [[c.strip() for c in r.strip("|").split("|")] for r in rows]
            # 2026-11-06 收紧：原来判据是「把第二行拼起来只剩 `: - 空白` 且有短横」，
            # 于是 `| - - |` 这种**单元格内部带空格**的伪分隔行也被放行，列数直接错位。
            # 现在逐格判：每格必须是 `-` / `:--` / `--:`（GFM 允许单短横，别再收紧，
            # 否则 `|--:|` 这种合法写法会被判成普通数据行）。列数因此由分隔行自己决定。
            sep = len(cells) > 1 and all(re.fullmatch(r":?-+:?", c) for c in cells[1])
            head = cells[0] if sep else None
            body = cells[2:] if sep else cells
            t = ['<div class="tw"><table>']
            if head:
                t.append("<thead><tr>" + "".join("<th>%s</th>" % inline(c) for c in head) + "</tr></thead>")
            t.append("<tbody>")
            for r in body:
                t.append("<tr>" + "".join("<td>%s</td>" % inline(c) for c in r) + "</tr>")
            t.append("</tbody></table></div>")
            out.append("".join(t))
            continue

        # 标题
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            lv = len(m.group(1))
            txt = m.group(2)
            if lv == 1 and top and not h1_skipped:
                h1_skipped = True  # 首个 h1 由页面头部承担，正文不重复
                i += 1
                continue
            out.append("<h%d>%s</h%d>" % (lv, inline(txt), lv))
            i += 1
            continue

        # 引用块（连续 > 行合并）
        if s.lstrip().startswith(">"):
            buf = []
            while i < n and lines[i].lstrip().startswith(">"):
                buf.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            inner = md_to_html("\n".join(buf), top=False)
            out.append("<blockquote>%s</blockquote>" % inner)
            continue

        # 列表（连续列表行，含缩进嵌套）
        if RE_LIST.match(s):
            items = []
            while i < n:
                ln = lines[i]
                mm = RE_LIST.match(ln.rstrip())
                if mm:
                    ind = len(mm.group(1).replace("\t", "  "))
                    kind = "-" if not mm.group(2)[0].isdigit() else "#"
                    items.append((ind, kind, mm.group(3)))
                    i += 1
                elif ln.strip() == "":
                    # 空行后若下一行仍是列表，视为同组
                    j = i + 1
                    while j < n and lines[j].strip() == "":
                        j += 1
                    if j < n and RE_LIST.match(lines[j].rstrip()):
                        i = j
                        continue
                    break
                else:
                    break
            out.append(render_list(items))
            continue

        # 段落
        buf = [s]
        i += 1
        while i < n:
            nx = lines[i].rstrip()
            if (not nx.strip() or nx.lstrip().startswith(("|", ">", "#", "```"))
                    or RE_LIST.match(nx) or re.fullmatch(r"\s*([-*_])\s*(\1\s*){2,}", nx)):
                break
            buf.append(nx)
            i += 1
        out.append("<p>%s</p>" % "<br>".join(inline(x) for x in buf))

    return "\n".join(out)


# ---------- 组装数据 ----------
# 2026-11-06 整合：原来这里写死 LINE_ORDER（9 条线名）。
# index.md 加一条线要手改这里，漏改的线在导航里掉进「未分组」排最末，且体检不报。
# 顺序唯一来源改为 index.md 项目区，由 kb_core.parse_lines() 解析。


def build():
    """采集 → 渲染 → 统计，返回 {"data": DATA, "ordered": pages}。

    2026-11-06：从模块级搬到函数里。原来 `import _cyber_data` = 跑一遍全库，
    既不可单测、也让"导入失败"与"内容坏了"混成同一个错误。
    """
    global PAGES, WMAP, WID
    PAGES = collect_pages()
    # 文件名 → (组, 标题)，供 [[双链]] 解析
    WMAP = name_map(PAGES)
    # 2026-11-06 链接修复：双链必须指向**页面 id**，不是页面标题。
    # 页面 id 的唯一形态是 `组/文件名`（kb_core.collect_pages 里 `g + "/" + key`），
    # 前端 routeFromHash 用 `location.hash.slice(1)` 直接拿它当键查 D.page。
    # 旧实现用标题拼 `#/{组}/{标题}`，两处都错：① 模板写死的前导 `/` 让 slice(1) 得到
    # `/system/总目录`，键里没有这个斜杠 → 必然 404；② 标题与文件名并不相等
    # （总目录→index、00 铁律→00-铁律、用户偏好→user-偏好、经验与知识全表→_索引），
    # 即使去掉斜杠仍有 4 类彻底查不到。实测：147 处正文内链 0 处能打开。
    WID = {p["key"]: p["id"] for p in PAGES}
    WID.setdefault("index", "system/index")

    # ---------- 组装数据 ----------
    # 2026-11-06 整合：原来这里写死 LINE_ORDER（9 条线名）。
    # index.md 加一条线要手改这里，漏改的线在导航里掉进「未分组」排最末，且体检不报。
    # 顺序唯一来源改为 index.md 项目区，由 kb_core.parse_lines() 解析。
    records = []
    _ordered = PAGES
    for pg in _ordered:
        body = md_to_html(pg["md"])
        records.append({
            "g": pg["g"],
            "t": pg["t"],
            "s": pg["status"],
            "to": pg["tone"],
            "ln": pg["line"],
            "rl": pg["role"],
            "h": body,
            "n": pg["words"],
            "mt": pg["mtime"],
        })

    cnt = {}
    for r in records:
        cnt[r["g"]] = cnt.get(r["g"], 0) + 1

    proj_status = {}
    for r in records:
        # 2026-11-06 三模块入口整合：原来这里还写着 `and r["t"] != "项目总表"`。
        # `_总表` 早在 kb_core.collect_pages() 采集层就被排除了，这个条件永远不会命中——
        # 留着它，读代码的人会以为采集里还有 `_总表`，与采集层的注释互相打脸。
        if r["g"] == "projects" and r["s"]:
            proj_status[r["s"]] = proj_status.get(r["s"], 0) + 1

    # TONE 从 kb_status 导入（见文件上方 import），不再本地重算
    proj_list = [
        {"l": k, "n": v, "t": TONE.get(k, "dim")}
        for k, v in sorted(proj_status.items(), key=lambda x: (-x[1], x[0]))
    ]

    stats = [
        # 2026-11-06：原来这里写 `cnt["projects"] - 1` 手动扣掉 _总表，而侧栏 groupCount
        # 用的是未扣减的原始数——同屏出现「25 项目档案 / 26 FILES」。现在 _总表 在采集层
        # 就被排除，这里不再减。
        {"n": cnt.get("projects", 0), "l": "PROJECTS", "d": "项目档案"},
        {"n": cnt.get("experience", 0), "l": "EXPERIENCE", "d": "经验案例"},
        {"n": cnt.get("knowledge", 0), "l": "KNOWLEDGE", "d": "知识条目"},
        {"n": cnt.get("system", 0), "l": "SYSTEM", "d": "规则与索引"},
    ]

    # 目标线（来自 index.md）——界面上的导航顺序与状态分布都由它驱动
    lines = parse_lines()
    line_stat = {}
    for r in records:
        if r["g"] == "projects" and r["ln"]:
            line_stat[r["ln"]] = line_stat.get(r["ln"], 0) + 1

    data = {
        "pages": records,
        "groups": [{"id": g, "code": c, "label": l} for g, c, l in GROUPS],
        "stats": stats,
        "projStatus": proj_list,
        "built": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "total": len(records),
        "lines": [{"name": ln["name"], "status": ln["status"], "n": line_stat.get(ln["name"], 0)}
                  for ln in lines],
    }


    return {"data": data, "ordered": PAGES}
