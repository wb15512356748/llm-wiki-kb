# -*- coding: utf-8 -*-
"""cold.py — 经验条目的保鲜时钟 + 项目页状态盘点（只列，不删，不替你决定）

时钟（2026-11-08 定稿，用户口径）
--------------------------------
**经验通则只有一档时钟**：
    60 天未触发  → 观察（只进清单）
    120 天未触发 → 可冷藏（标 `〔冷藏：YYYY-MM-DD〕`，移出 `_索引` 常读区）
    冷藏满 60 天 → **冷藏期满，周盘点里报给用户决定去向**（归档／继续冷藏／恢复）
永不物理删。

为什么只有一档：通则按定义跨线，没有"所属线"，按线分档问不出答案（2026-11-08 更正）。

项目页不参与这个时钟
--------------------
项目页只做**状态盘点**：`inventory()` 输出全表，由用户在每周全量体检里修正。
`进行中` 的页不参与任何退役流程，也不提名"是否完结"——结没结由人改状态，机器不猜。

用法
----
    python _tools/cold.py             # 60 天档，打印总览
    python _tools/cold.py 90          # 改阈值
    from cold import inventory        # 周盘点表格（check_kb 全量模式调用）
退出码：恒为 0（提示性工具，不参与 kb.py 判绿）。
"""
import datetime
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
E = os.path.join(ROOT, "wiki", "experience")
P = os.path.join(ROOT, "wiki", "projects")
INV = os.path.join(HERE, "_weekly_inventory.md")

sys.path.insert(0, HERE)
import kb_core
# 产出区位置由 kb_core 显式给出，不再从 ROOT 反推。
OUT = kb_core.OUTPUT_AREA
try:
    import kb_status as S               # 状态口径唯一实现，别在这里重写一套
except Exception:                       # 万一被单独拷走跑
    S = None

MARK = re.compile(r"〔冷藏：(\d{4}-\d{2}-\d{2})〕")


def read(p):
    return io.open(p, encoding="utf-8", errors="replace").read()


def status_of(text):
    if S is not None:
        return S.status_of(text)[0] or "未标注"
    m = re.search(r"状态[：:]\s*([^\n]{0,40})", text[:800])
    return m.group(1).strip() if m else "未标注"


def valid_ids():
    """{编号: (标题, 首行原文)}，顺带取冷藏标记。"""
    out = {}
    for fn in sorted(os.listdir(E)):
        if not fn.endswith(".md"):
            continue
        for line in read(os.path.join(E, fn)).split("\n"):
            m = re.match(r"^\*\*([A-H]\d{1,2}) · (.+)\*\*\s*$", line)
            if m:
                out[m.group(1)] = m.group(2).strip()
    return out


def cold_marked():
    """已标〔冷藏〕的编号 → 冷藏日期。标记写在标题行内，不动 `**E18 · ` 前缀，
    否则 EXP_PAT 会数不到它，条目会从体检里静默消失。"""
    out = {}
    for fn in sorted(os.listdir(E)):
        if not fn.endswith(".md"):
            continue
        for line in read(os.path.join(E, fn)).split("\n"):
            m = re.match(r"^\*\*([A-H]\d{1,2}) · .+\*\*\s*$", line)
            if m:
                mk = MARK.search(line)
                if mk:
                    out[m.group(1)] = mk.group(1)
    return out


def valid_pages():
    out = {}
    for fn in sorted(os.listdir(P)):
        if not fn.endswith(".md") or fn.startswith("_"):
            continue
        t = read(os.path.join(P, fn))
        out[fn[:-3]] = status_of(t) or "进行中"   # 缺状态＝没说＝没完（两档模型）
    return out


def page_meta(name):
    """页的辅助信息：目标线、有无场规、有无下一步、有无坑表述。"""
    t = read(os.path.join(P, name + ".md"))
    m = re.search(r"目标线：\s*([^\s｜|（(]+)", t)
    return {
        "line": m.group(1) if m else "",
        "court": bool(re.search(r"^## 场规", t, re.M)),
        "next": bool(re.search(r"^## .*(下一步|待办)", t, re.M)),
        "pit": bool(re.search(r"坑|教训|注意", t)),
    }


def structural():
    """被结构引用的编号：铁律证据链 / `同类：` 互指 / 场规指路。"""
    out = set()
    law = os.path.join(E, "00-铁律.md")
    if os.path.exists(law):
        t = read(law)
        out |= set(re.findall(r"\b([A-H]\d{1,2})\b", t.split("## 零、铁律", 1)[-1]))
    for fn in sorted(os.listdir(E)):
        if not fn.endswith(".md"):
            continue
        for line in read(os.path.join(E, fn)).split("\n"):
            if line.startswith("同类："):
                out |= set(re.findall(r"\b([A-H]\d{1,2})\b", line))
    for fn in sorted(os.listdir(P)):
        if not fn.endswith(".md"):
            continue
        t = read(os.path.join(P, fn))
        m = re.search(r"^## 场规", t, re.M)
        if m:
            sec = t[m.end():]
            nxt = re.search(r"^## ", sec, re.M)
            if nxt:
                sec = sec[:nxt.start()]
            out |= set(re.findall(r"\b([A-H]\d{1,2})\b", sec))
    return out


def log_blocks():
    texts = []
    if os.path.exists(os.path.join(ROOT, "log.md")):
        texts.append(read(os.path.join(ROOT, "log.md")))
    ld = os.path.join(ROOT, "log")
    if os.path.isdir(ld):
        for fn in sorted(os.listdir(ld)):
            if fn.endswith(".md"):
                texts.append(read(os.path.join(ld, fn)))
    blocks = []
    for t in texts:
        hits = list(re.finditer(r"^## \[(\d{4}-\d{2}-\d{2})\] ([a-z]+) \| (.+)$", t, re.M))
        for i, m in enumerate(hits):
            end = hits[i + 1].start() if i + 1 < len(hits) else len(t)
            blocks.append((m.group(1), m.group(2), t[m.start():end]))
    return blocks


def out_mtime(page):
    d = os.path.join(OUT, page)
    if not os.path.isdir(d):
        return None
    newest = None
    for dirpath, _dirs, files in os.walk(d):
        for fn in files:
            try:
                m = os.path.getmtime(os.path.join(dirpath, fn))
            except OSError:
                continue
            if newest is None or m > newest:
                newest = m
    return datetime.date.fromtimestamp(newest) if newest else None


def scan(days=60):
    """返回一次盘点的全部数据，供 print 与 inventory 共用。"""
    ids, pages, blocks = valid_ids(), valid_pages(), log_blocks()
    today = datetime.date.today()

    last = {}
    for d, kind, body in blocks:
        if kind not in ("fix", "ingest", "query"):
            # lint / claim / done 都是记账：里面提一句"E20 晋升"不等于用过 E20。
            continue
        try:
            day = datetime.date(*[int(x) for x in d.split("-")])
        except ValueError:
            continue
        for k in re.findall(r"\b([A-H]\d{1,2})\b", body):
            if k in ids and (k not in last or day > last[k]):
                last[k] = day
        for name in pages:
            if name in body and (name not in last or day > last[name]):
                last[name] = day

    span = (today - min([datetime.date(*[int(x) for x in d.split("-")]) for d, _k, _b in blocks])).days if blocks else 0
    st = {k for k in structural() if k in ids}
    marked = cold_marked()

    def age(k):
        return (today - last[k]).days if k in last else None

    observe, cold, expired, never = [], [], [], []
    for k in sorted(ids):
        if k in marked:
            try:
                base = datetime.date(*[int(x) for x in marked[k].split("-")])
            except ValueError:
                continue
            d = (today - base).days
            if d >= days:
                expired.append((k, d, marked[k]))
            continue
        a = age(k)
        if a is None:
            never.append(k)
        elif a >= days * 3:
            expired.append((k, a, ""))      # 该冷藏却漏标：天数已够两轮
        elif a >= days * 2:
            cold.append((k, a))
        elif a >= days:
            observe.append((k, a))

    return {
        "today": today, "span": span, "days": days,
        "ids": ids, "pages": pages, "last": last, "st": st,
        "observe": observe, "cold": cold, "expired": expired, "never": never,
        "marked": marked,
    }


def inventory(days=60):
    """周盘点表：所有项目页的状态一览，供用户修正。返回 markdown 文本。"""
    d = scan(days)
    today, last = d["today"], d["last"]
    rows = ["# 项目页状态盘点（%s）" % today.isoformat(), "",
            "> 由 `kb.py all --full` 自动生成，只列不改。**修正方式：告诉我「X 页改成完成/进行中/…」**，我改页头与 index。",
            "> 时钟：经验通则 60 观察 / 120 冷藏 / 冷藏满 60 天报你决定；**项目页不参与时钟，`进行中` 的页尤其不参与**。", "",
            "| 页 | 状态 | 目标线 | 日志最后提及 | 产出区最后修改 | 场规 | 下一步 | 备注 |",
            "|---|---|---|---|---|---|---|---|"]
    for name in sorted(d["pages"]):
        s = d["pages"][name]
        meta = page_meta(name)
        a = last.get(name)
        mt = out_mtime(name)
        note = ""
        if s == "未标注":
            note = "**缺状态**"
        elif s == "完成" and meta["pit"] and not meta["court"]:
            note = "有坑无场规，待收尾"
        elif s == "进行中":
            note = "进行中：不参与退役时钟"
        rows.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            name, s, meta["line"] or "—",
            ("%d 天前" % (today - a).days) if a else "无记录",
            mt.isoformat() if mt else "无目录",
            "有" if meta["court"] else "—",
            "有" if meta["next"] else "—",
            note))
    rows.append("")
    rows.append("## 冷藏期满（等你决定去向）")
    rows.append("")
    if d["expired"]:
        rows.append("| 编号 | 冷藏开始 | 已冷藏 | 天数来源 | 可选取向 |")
        rows.append("|---|---|---|---|---|")
        for k, n, base in d["expired"]:
            rows.append("| %s | %s | %d 天 | %s | 归档／继续冷藏／恢复 |" % (
                k, base or "—", n, "标记" if base else "**漏标**（早该冷藏）"))
    else:
        rows.append("（当前没有。出现时会自动列在这里。）")
    rows.append("")
    rows.append("## 经验时钟")
    rows.append("")
    rows.append("- 观察（≥%d 天）：%s" % (days, "、".join("%s(%d天)" % x for x in d["observe"]) or "无"))
    rows.append("- 可冷藏（≥%d 天）：%s" % (days * 2, "、".join("%s(%d天)" % x for x in d["cold"]) or "无"))
    rows.append("- 从未在工作日志出现：%d 条（结构引用 %d 条，无记录 %d 条）"
                % (len(d["never"]), len([k for k in d["never"] if k in d["st"]]),
                   len([k for k in d["never"] if k not in d["st"]])))
    rows.append("")
    text = "\n".join(rows)
    io.open(INV, "w", encoding="utf-8").write(text)
    return text


def main():
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    d = scan(days)
    print("观察窗口：%d 天（日志最早条目至今）｜时钟 %d 观察 / %d 冷藏 / 冷藏满 %d 天报你决定"
          % (d["span"], days, days * 2, days))
    if d["span"] < days * 2:
        print("  ⚠ 窗口不足 %d 天：只出观察名单，不做任何处置建议。" % (days * 2))
    print()
    print("经验：%d 条" % len(d["ids"]))
    print("  结构引用（不算冷）：%d 条 —— %s"
          % (len(d["st"]), " ".join(sorted(d["st"]))))
    nr = [k for k in d["never"] if k not in d["st"]]
    print("  从未在工作日志出现：%d 条（其中无任何记录 %d 条）" % (len(d["never"]), len(nr)))
    for label, rows, th in (("观察", d["observe"], days),
                            ("可冷藏", d["cold"], days * 2),
                            ("冷藏期满/漏标", [(k, n) for k, n, _b in d["expired"]], days * 3)):
        if rows:
            print("  [%s] %d 条：%s" % (label, len(rows),
                  "、".join("%s(%d天)" % x for x in rows)))
    print()
    print("项目页：%d 个（不参与时钟，只做状态盘点）" % len(d["pages"]))
    dist = {}
    for p, s in d["pages"].items():
        dist.setdefault(s, []).append(p)
    print("  状态分布：" + " · ".join("%s %d" % (s, len(v)) for s, v in sorted(dist.items())))
    un = dist.get("未标注", [])
    if un:
        print("  [缺状态] %s" % "、".join(sorted(un)))
    print("  完整表格：跑 `kb.py all --full`，或看 `_tools/_weekly_inventory.md`")
    print()
    print("处置：观察（不动）→ 冷藏（标〔冷藏：日期〕，移出 _索引 常读区）→ 冷藏满 %d 天报你决定。" % days)
    print("  永不物理删；`_archived\\` 不在 git 里，没有版本历史兜底。")
    inventory(days)
    print("  盘点表已写：_tools/_weekly_inventory.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
