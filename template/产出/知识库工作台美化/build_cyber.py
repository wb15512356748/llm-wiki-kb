# -*- coding: utf-8 -*-
"""生成「赛博工作台」——知识库唯一的可视化工作台（霓虹交互版）。

2026-11-05 合并为单一版本
------------------------
- 旧「赛博终端版」已下线，不再保留第二份产物，从根上消除「两个美化版分叉」。
- 数据采集段下沉到 `_cyber_data.py`（只读 md，不写文件），本脚本只管渲染与写盘。
- 客户端链接状态取自 `<库根>\\_tools\\check_links.py` 的 `detect()`，只此一份判据。

用法：python build_cyber.py
产物：赛博工作台.html（单文件自包含，file:// 双击即开，无外部字体/图片/CDN）
"""
import io
import json
import os
import re
import sys
import html as html_lib
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
# 本文件在 `<库根>\产出\知识库工作台美化\`，上一级是产出区，再上一级才是库根。
# 按 __file__ 推导，库改名、换盘、换机器都不用改代码。
KB = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(HERE, "赛博工作台.html")
TEMPLATE_FILE = os.path.join(HERE, "_neon_template.html")

sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(KB, "_tools"))

import _cyber_data as D  # noqa: E402

# 2026-11-06：数据层改成 build() 后，采集发生在这一行——import 本身不再跑全库。
_built = D.build()
raw = _built["data"]
_ordered = _built["ordered"]
plain = D.plain
GROUPS = D.GROUPS

# 链接状态：库内检测器是唯一数据源；取不到就写 None，界面显示「未检测」而不是假装正常。
# assume_fresh=True：本脚本成功返回即代表产物已刷新，入口维度按生成后状态计入。
try:
    import check_links
    links = check_links.detect(assume_fresh=True)
except Exception as exc:  # 检测器异常不能连带生成失败
    links = None
    print("[warn] 客户端链接状态未取到：%s" % exc)

# 体检结论：由 check_kb.py 落盘到 _tools/_lint_result.json，工作台只读不判。
# 2026-11-06 三模块整合新增——整合前体检结论只写进 log.md，工作台完全读不到，
# 界面上看不出「上次体检有没有错」。现在它是快照的一部分。
try:
    import kb_core
    lint = kb_core.load_lint()
    lint_stale = kb_core.lint_is_stale(lint)
except Exception as exc:
    lint, lint_stale = None, True
    print("[warn] 体检结论未取到：%s" % exc)


def content_lead(md, max_chars=260):
    """提取首个正文小节作为卡片 / 文档页摘要，跳过标题、引用块和元信息行。"""
    collecting = False
    parts = []
    for line in md.splitlines():
        text = line.strip()
        heading = re.match(r"^(#{1,6})\s+(.+)", text)
        if heading:
            if collecting:
                break
            if len(heading.group(1)) >= 2:
                collecting = True
            continue
        if not collecting:
            if not text or text.startswith((">", "|", "```")) or re.match(r"^[-*_]{3,}$", text):
                continue
            if re.match(r"^(状态|目标线|实体位置|档案更新|更新时间|相关|同线|边界)\s*[:：]", text):
                continue
            collecting = True
        if collecting and re.match(r"^[-*_]{3,}$", text):
            if parts:
                break
            continue
        if collecting and text and not text.startswith(("|", "```")):
            cleaned = plain(text)
            if cleaned:
                parts.append(cleaned)
            if sum(len(x) for x in parts) >= max_chars:
                break
    lead = " ".join(parts).strip()
    return lead[:max_chars].rstrip() + ("…" if len(lead) > max_chars else "")


# 将采集层的 records 结构适配为霓虹界面使用的页面、分组与检索模型
pages = []
for record, source_page in zip(raw["pages"], _ordered):
    page_id = record["g"] + "/" + source_page["key"]
    status = record["s"] or "未标注"
    pages.append({
        "id": page_id,
        "t": record["t"],
        "g": record["g"],
        "body": record["h"],
        # 2026-11-06 去掉 "raw"：它和 body 是同一份内容的两种表示（纯文本 / HTML），
        # 合计 87 K 字符、约占内嵌数据的 1/3。搜索本来只需要「能 grep 的文本」，
        # 由 JS 在启动时从 body 提取一次即可（现有 plainText 就是干这个的）。
        # 少这一份，产物从 601 KB 降到约 470 KB，且不存在两份文本互相漂移的可能。
        "lead": content_lead(source_page["md"]),
        "word": record["n"],
        "line": record["ln"],
        "role": record["rl"],
        "st": {"l": status, "t": record["to"] or "dim"},
        "mt": record.get("mt", 0),
    })
page_map = {p["id"]: p for p in pages}

groups = []
for group_id, code, label in GROUPS:
    group = {"id": group_id, "code": code, "name": label, "items": [], "subs": []}
    group_pages = [p for p in pages if p["g"] == group_id]
    if group_id == "projects":
        sub_names = []
        sub_map = {}
        for p in group_pages:
            item = {"id": p["id"], "t": p["t"], "role": p["role"]}
            line = p["line"] or "未分组"
            if line not in sub_map:
                sub_names.append(line)
                sub_map[line] = []
            sub_map[line].append(item)
        group["subs"] = [{"name": name, "items": sub_map[name]} for name in sub_names]
    else:
        group["items"] = [{"id": p["id"], "t": p["t"], "role": p["role"]} for p in group_pages]
    groups.append(group)

projects = [{
    "id": p["id"], "t": p["t"], "g": p["line"] or "未分组"
} for p in pages if p["g"] == "projects"]

# 最近更新：只取内容页（系统页每轮都变，列进来没有信息量）
_recent = sorted([p for p in pages if p["g"] != "system"], key=lambda x: -x["mt"])[:6]
RECENT = [{"id": p["id"], "t": p["t"], "g": p["g"], "mt": p["mt"]} for p in _recent]

data = {
    "built": raw["built"],
    "total": raw["total"],
    "stats": [{"v": s["n"], "l": s["l"], "d": s["d"]} for s in raw["stats"]],
    "projStatus": raw["projStatus"],
    "projTotal": len(projects),
    "projects": projects,
    "groups": groups,
    "page": page_map,
    # 2026-11-06 再精简：`nav` 与 `index` 曾是逐字节相同的两份（各 50 条、约 4 KB），
    # 前者只给命令面板用、后者只给搜索用，字段完全一样。合并成一份，前端两处都读 index。
    "index": [{"id": p["id"], "t": p["t"], "g": p["g"]} for p in pages],
    "links": links,
    "recent": RECENT,
    # 目标线来自 index.md（kb_core.parse_lines），不再是 _cyber_data 里的硬编码
    "lines": raw.get("lines", []),
    # 体检结论：ok / errors / warns / linkage 与「是否过期」一起进界面
    "lint": None if not lint else {
        "ranAt": lint.get("ran_at", ""),
        "mode": lint.get("mode", ""),
        "ok": bool(lint.get("ok")),
        "nErr": len(lint.get("errors") or []),
        "nWarn": len(lint.get("warns") or []),
        # 2026-11-06：第三档"提示"。它不参与判绿，只让人知道"有些事该看一眼"。
        # 之前容量提醒挂在 warns 里，LINT 灯天天黄，等于把唯一的告警位废掉。
        "nInfo": len(lint.get("infos") or []),
        "errors": (lint.get("errors") or [])[:12],
        "warns": (lint.get("warns") or [])[:12],
        "infos": (lint.get("infos") or [])[:12],
        "linkage": lint.get("linkage") or [],
        "pages": lint.get("pages", 0),
        "stale": lint_stale,
    },
}

with io.open(TEMPLATE_FILE, encoding="utf-8") as f:
    template = f.read()
with io.open(os.path.join(HERE, "_neon.css"), encoding="utf-8") as f:
    css = f.read()
with io.open(os.path.join(HERE, "_neon.js"), encoding="utf-8") as f:
    js = f.read()

# 内嵌 JSON 必须把所有 `<` 转成 \u003c。
# 2026-11-06 修的是一处静默致命 bug：原来只把 `</` 换成 `<\/`，只防了闭合标签。
# 实际炸点是 **开始标签**——「工作台课件导入」页正文里有一句 `<script src="课件包-x.js">`，
# 它作为纯文本进了 JSON 的 raw 字段，浏览器解析 HTML 时不看 JSON 引号，照样把它当成
# 新 script 元素：于是出现 3 个 `<script` / 2 个 `</script>`，第一个 script 被提前截断，
# `window.KB_DATA` 从未赋值，整个工作台白屏——而 build_cyber 退出码 0、体检 0 error。
# 转义全部 `<` 之后，任何正文都不可能再影响文档结构。
payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
html = (template
        .replace("__CSS__", css)
        .replace("__JS__", js)
        .replace("__TOTAL__", str(data["total"]))
        .replace("__GROUPS__", str(len(data["groups"])))
        .replace("__DATA__", payload))

# 自检：产物里 `<script` 的个数必须与 `</script>` 相等，脚本块才没被正文撑破。
# 这里不做修复，只报警——真出问题时宁可让人看见，也不要又生成一个"看起来正常"的坏页面。
if html.count("<script") != html.count("</script>"):
    print("[ERROR] 产物脚本块不配对：<script %d 个 / </script> %d 个"
          % (html.count("<script"), html.count("</script")))
    sys.exit(1)

# 自检：正文内链必须能被前端路由解析回 D.page 的键。
# 2026-11-06 加。此前 147 处正文内链 100% 打不开，两道既有检查都是绿的：
#   - 上面那条只看 <script> 配对；
#   - kb 体检的 check_links 只看 md 源里 [[x]] 有没有同名文件。
# 没人验「渲染出来的 href，点下去能不能查回页面」——正是这个空档让 href 写成
# `#/组/标题`（多一个斜杠、且拿标题当键）一直没人发现。这条补的就是这一层。
_fatal, _soft = [], []
_pages = data.get("page") or {}
for _pid, _pg in _pages.items():
    for _m in re.finditer(r'<a\s[^>]*href="([^"]*)"', _pg.get("body") or ""):
        _href = html_lib.unescape(_m.group(1))
        if not _href.startswith("#"):
            if _href.startswith(("http://", "https://", "mailto:", "data:")):
                continue
            # 指向库内文件的相对链接：源文件在，只是单文件工作台打不开它。
            # 2026-11-06 修：原来这类一律判 error 并中止写盘——某天正文引用一个
            # `raw\xxx.md`，整个产物就生不出来，惩罚远大于问题本身。现在分两级：
            # 文件确实在 → 只提示；连文件都找不到 → 才是真死链。
            _hit = any(os.path.exists(os.path.join(_b, _href))
                       for _b in (KB, os.path.join(KB, "wiki"),
                                  os.path.join(KB, _pid.split("/")[0])))
            if _hit:
                _soft.append((_pid, _href))
            else:
                _fatal.append((_pid, _href, "相对链接，库内也找不到该文件"))
            continue
        if urllib.parse.unquote(_href[1:]) not in _pages:
            _fatal.append((_pid, _href, "路由查不到页面"))
if _soft:
    print("[warn] %d 处正文链接指向库内文件（源文件在，单文件工作台打不开，可接受）："
          % len(_soft))
    for _pid, _href in _soft[:5]:
        print("        %s → %s" % (_pid, _href))
if _fatal:
    for _pid, _href, _why in _fatal[:10]:
        print("[ERROR] 内链失效（%s）：%s → %s" % (_why, _pid, _href))
    print("[ERROR] 共 %d 处内链打不开，已中止写盘" % len(_fatal))
    sys.exit(1)

with io.open(OUT, "w", encoding="utf-8") as f:
    f.write(html)

print("已生成:", OUT)
print("  页面 %d / 目标线 %d / 体积 %.0f KB" % (
    data["total"], len(data["lines"]), os.path.getsize(OUT) / 1024.0))
print("  链接状态:", ("%s · %s" % (links["overallLabel"], links["summary"])) if links else "未检测")
if not lint:
    print("  体检结论: 未检测（先跑 _tools/kb.py lint）")
else:
    print("  体检结论: %s · %d error / %d warning / %d 提示%s" % (
        lint.get("ran_at", "?"), len(lint.get("errors") or []), len(lint.get("warns") or []),
        len(lint.get("infos") or []),
        " · ⚠ 已过期（库内 md 比这次体检新）" if lint_stale else ""))
