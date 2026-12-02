# -*- coding: utf-8 -*-
"""客户端链接状态检测：WorkBuddy / Trae 与知识库、工作台是否真的通。

设计原则
--------
1. 只读。除 `--json` 时写 `_links_status.json` 外不改任何文件。
2. 两个客户端用**同一套判据、同一套文案、同一组状态枚举**。
3. 判据落在可观察的事实上：文件是否存在、内容是否指向存在的目标、产物是否比源新。
   **不看配置文件的自述**——`ok:true` 不算数。
4. 工作台现场调 `detect()` 取数；`_links_status.json` 只是 `--json` 的调试快照，没有消费者。

状态枚举（四态，全库统一）
--------------------------
| 状态 | 代码 | 判据 |
|---|---|---|
| 已连接 | linked   | 规则加载、工作区根、写入通道、规则自洽、入口可达 —— 五项全绿（`na` 不算失败） |
| 降级   | degraded | 主体可用，但入口落后或存在配置隐患 |
| 未连接 | offline  | 规则文件、根锚点、写入通道任一缺失 |
| 停用   | disabled | 用户在 `links_config.json` 里显式关闭 |

用法
----
    python _tools/check_links.py           # 打印状态表
    python _tools/check_links.py --json    # 额外落一份调试快照（无消费者，别当输入）
"""
import glob
import io
import json
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HOME = os.path.expanduser("~")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kb_core  # noqa: E402

ROOT = kb_core.ROOT
CYBER = kb_core.CYBER
STATUS_JSON = os.path.join(ROOT, "_tools", "_links_status.json")
CONFIG = os.path.join(ROOT, "_tools", "links_config.json")

TRAE_USER = os.path.join(os.environ.get("APPDATA", ""), "Trae CN", "User")
TRAE_MCP_USER = os.path.join(TRAE_USER, "mcp.json")
TRAE_RULES_USER = os.path.join(HOME, ".trae-cn", "user_rules")

STATE_LABEL = {"linked": "已连接", "degraded": "降级",
               "offline": "未连接", "disabled": "停用"}
STATE_ORDER = {"linked": 0, "degraded": 1, "offline": 2, "disabled": 3}

CMD_PAT = re.compile(r"([A-Za-z]:[\\/][^\s`'\"|]+?\.py\b|[\w./\\-]+?\.py\b)")


def read(p):
    with io.open(p, encoding="utf-8", errors="replace") as f:
        return f.read()


def newest_md():
    """“入口是否落后”的基准：库内被渲染的页面，不是全库 md。"""
    try:
        pages = kb_core.collect_pages()
    except Exception:
        pages = []
    if not pages:
        return 0.0, ""
    top = max(pages, key=lambda p: p["mtime"])
    name = os.path.relpath(top["path"], ROOT).replace("\\", "/") if top["path"] else top["key"]
    return float(top["mtime"]), name


def _resolve_cmd(raw):
    """把规则文件里出现的 .py 路径解析成真实文件，找不到返回 None。"""
    raw = raw.replace("\\", "/")
    if re.match(r"^[A-Za-z]:", raw) or raw.startswith("/"):
        return raw if os.path.exists(raw) else None
    for b in (ROOT, os.path.join(ROOT, "_tools"), kb_core.WORKBENCH):
        p = os.path.join(b, raw)
        if os.path.exists(p):
            return p
    return None


def check_cmds(paths):
    """规则文件里出现的 .py 收尾命令，指向的脚本必须真实存在。"""
    bad, seen = [], 0
    for p in paths:
        if os.path.isdir(p):
            files = [os.path.join(p, f) for f in os.listdir(p) if f.endswith(".md")]
        elif os.path.exists(p):
            files = [p]
        else:
            continue
        for f in files:
            for line in read(f).splitlines():
                low = line.lower()
                if "python" not in low and ".exe" not in low:
                    continue
                for raw in CMD_PAT.findall(line):
                    seen += 1
                    if _resolve_cmd(raw) is None:
                        bad.append("%s → %s" % (os.path.basename(f), raw))
    return bad, seen


FRESH = {"on": False}


def entry_check():
    """工作台必须存在，且不比最新 md 旧。"""
    if FRESH["on"]:
        return "ok", "本次生成同时刷新，产物与 md 同步"
    newest, who = newest_md()
    stale = []
    for name, p in (("赛博工作台.html", CYBER),):
        if not os.path.exists(p):
            stale.append("%s 不存在" % name)
        elif os.path.getmtime(p) < newest:
            stale.append("%s 落后 %d 秒" % (name, int(newest - os.path.getmtime(p))))
    if stale:
        return "warn", "；".join(stale) + ("（源 %s）" % who if who else "")
    return "ok", ("赛博工作台比 %s 新" % who) if who else "赛博工作台存在"


def wb_memory():
    hits = glob.glob(os.path.join(HOME, ".workbuddy", "user-*", "MEMORY.md"))
    return max(hits, key=os.path.getmtime) if hits else None


def detect_workbuddy():
    c = []
    mem = wb_memory()
    if not mem:
        c.append(("规则加载", "fail", "未找到 ~/.workbuddy/user-*/MEMORY.md"))
    elif "index.md" not in read(mem):
        c.append(("规则加载", "fail", "MEMORY.md 里没有指向 index.md 的启动指针"))
    else:
        c.append(("规则加载", "ok", "启动指针 → index.md，新会话生效"))

    idx = os.path.join(ROOT, "index.md")
    if os.path.exists(idx):
        c.append(("工作区根", "ok", "按会话工作目录 + 启动指针定位，无需锚点"))
    else:
        c.append(("工作区根", "fail", "index.md 不存在，启动指针无处可落"))

    c.append(("写入通道", "ok", "内置文件读写，受个人文件保护约束"))

    bad, n = check_cmds([mem] if mem else [])
    if bad:
        c.append(("规则自洽", "warn", "；".join(bad[:2])))
    elif not n:
        c.append(("规则自洽", "na", "MEMORY.md 里没有 .py 收尾命令，本项不适用"))
    else:
        c.append(("规则自洽", "ok", "MEMORY.md 内 %d 条命令均指向存在的脚本" % n))

    s, n = entry_check()
    c.append(("入口可达", s, n))
    return c, "WorkBuddy 不自动读 AGENTS.md；改规则后需「新开会话」才生效"


def _load_mcp(path):
    if not os.path.exists(path):
        return None
    try:
        return json.loads(read(path))
    except Exception:
        return "BAD"


def _allow_ok(cfg):
    """filesystem 白名单是否覆盖本库。"""
    if not isinstance(cfg, dict):
        return False
    for s in (cfg.get("mcpServers") or {}).values():
        for a in (s.get("args") or []):
            if os.path.isdir(str(a)) and os.path.normcase(ROOT).startswith(os.path.normcase(str(a))):
                return True
    return False


def detect_trae():
    c = []
    rules_dir = os.path.join(ROOT, ".trae", "rules")
    rules = [f for f in os.listdir(rules_dir) if f.endswith(".md")] if os.path.isdir(rules_dir) else []
    u_rules = ([f for f in os.listdir(TRAE_RULES_USER) if f.endswith(".md")]
               if os.path.isdir(TRAE_RULES_USER) else [])
    if not rules:
        c.append(("规则加载", "fail", "缺少 .trae/rules/*.md，Trae 不会自动读 AGENTS.md"))
    elif not u_rules:
        c.append(("规则加载", "warn", "项目级 %d 个，但缺 ~/.trae-cn/user_rules/*.md"
                                      " —— 工作区不在库根时加载不到规则" % len(rules)))
    else:
        c.append(("规则加载", "ok", "项目级 %d 个 + 全局 %d 个，"
                                    "工作区选 产出\\<项目>\\ 也能加载" % (len(rules), len(u_rules))))

    # Trae 内置文件读写；MCP filesystem 白名单是可选增强，不是接入前提。
    # 有配置就验，没有就标 na——不能把“没装 MCP”当成“没接入”。
    project_mcp = os.path.join(ROOT, ".trae", "mcp.json")
    p_cfg, u_cfg = _load_mcp(project_mcp), _load_mcp(TRAE_MCP_USER)
    eff = None
    if _allow_ok(p_cfg):
        c.append(("工作区根", "ok", "项目级 .trae/mcp.json 生效，白名单覆盖本库"))
        eff = p_cfg
    elif _allow_ok(u_cfg):
        c.append(("工作区根", "ok", "用户级 mcp.json 生效，白名单覆盖本库"))
        eff = u_cfg
    elif "BAD" in (p_cfg, u_cfg):
        c.append(("工作区根", "fail", "mcp.json 解析失败，检查 JSON 语法"))
    else:
        c.append(("工作区根", "na", "未配置 MCP filesystem；Trae 用内置文件读写，工作区开在库根即可"))

    cmd = None
    if isinstance(eff, dict):
        for s in (eff.get("mcpServers") or {}).values():
            cmd = s.get("command")
            break
    if not eff:
        c.append(("写入通道", "na", "由 IDE 工作区授权，未走 MCP"))
    elif not cmd:
        c.append(("写入通道", "fail", "未配置 MCP command"))
    elif not os.path.exists(cmd):
        c.append(("写入通道", "fail", "MCP command 路径不存在：%s" % cmd))
    else:
        c.append(("写入通道", "ok", "MCP 入口可执行（%s）" % os.path.basename(cmd)))

    bad, n = check_cmds([rules_dir, TRAE_RULES_USER])
    if bad:
        c.append(("规则自洽", "warn", "；".join(bad[:2])))
    elif not n:
        c.append(("规则自洽", "na", "Trae 规则里没有 .py 收尾命令，本项不适用"))
    else:
        c.append(("规则自洽", "ok", "规则内 %d 条命令均指向存在的脚本" % n))

    s, n = entry_check()
    c.append(("入口可达", s, n))
    return c, "Trae 不自动读 AGENTS.md；改规则后需「重开工作区」，git 只在体检通过后 commit"


def judge(checks, disabled=False):
    if disabled:
        return "disabled"
    levels = [s for _, s, _ in checks]
    if "fail" in levels:
        return "offline"
    if "warn" in levels:
        return "degraded"
    return "linked"


def detect(assume_fresh=False):
    FRESH["on"] = assume_fresh
    try:
        return _detect()
    finally:
        FRESH["on"] = False


def _detect():
    disabled = set()
    if os.path.exists(CONFIG):
        try:
            disabled = set(json.loads(read(CONFIG)).get("disabled") or [])
        except Exception:
            disabled = set()

    tools = []
    for tid, name, kind, fn in (
        ("workbuddy", "WorkBuddy", "会话式 Agent · 主控", detect_workbuddy),
        ("trae", "Trae CN", "IDE Agent · 旁路", detect_trae),
    ):
        checks, switch = fn()
        st = judge(checks, tid in disabled)
        tools.append({
            "id": tid, "name": name, "kind": kind,
            "state": st, "label": STATE_LABEL[st],
            "checks": [{"k": k, "s": s, "n": n} for k, s, n in checks],
            "switch": switch,
            "passed": sum(1 for _, s, _ in checks if s == "ok"),
            "total": len(checks),
        })

    live = [t for t in tools if t["state"] != "disabled"]
    linked = [t for t in live if t["state"] == "linked"]
    if not live:
        overall = "disabled"
    elif len(linked) == len(live):
        overall = "linked"
    elif all(t["state"] == "offline" for t in live):
        overall = "offline"
    else:
        overall = "degraded"
    summary = "%d/%d 已连接" % (len(linked), len(live))
    others = {}
    for t in live:
        if t["state"] != "linked":
            others[t["label"]] = others.get(t["label"], 0) + 1
    if others:
        summary += "（%s）" % "、".join("%s %d" % (k, v) for k, v in others.items())

    import datetime
    return {
        "built": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "overall": overall, "overallLabel": STATE_LABEL[overall],
        "summary": summary, "online": len(linked), "live": len(live),
        "tools": tools,
    }


def write_json(data):
    """落一份调试快照。它不是任何模块的输入——界面与 CLI 都现场跑 detect()。"""
    with io.open(STATUS_JSON, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=2))
    return STATUS_JSON


def main():
    data = detect()
    print("客户端链接状态：%s · %s" % (data["overallLabel"], data["summary"]))
    for t in data["tools"]:
        print("  %-10s %s  %d/%d" % (t["name"], t["label"], t["passed"], t["total"]))
        for chk in t["checks"]:
            mark = {"ok": "OK ", "warn": "WARN", "fail": "FAIL", "na": " -- "}[chk["s"]]
            print("      [%s] %s — %s" % (mark, chk["k"], chk["n"]))
    if "--json" in sys.argv:
        print("已写:", write_json(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
