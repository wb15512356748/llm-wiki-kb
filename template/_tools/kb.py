# -*- coding: utf-8 -*-
"""kb.py — 知识库的**单一入口**（三模块整合）

整合前，「刷新工作台」和「体检」是两条并列的 python 命令，写在多个地方，
谁都不敢保证它们一直一致。现在只有这一条：

    python _tools\\kb.py all

子命令
------
    all      刷新工作台 → 体检 → 再刷新（把本轮体检结论回填进界面）。默认值
    refresh  只重建赛博工作台
    lint     只体检，并把结论写到 _tools/_lint_result.json
    rotate   log.md 轮转：超 96 KB 时把最老的条目按月搬进 `log/YYYY-MM.md`
    status   只读，打一行现状（不写任何文件）
    doctor   只读，检查三个模块的入口与数据结构是否健全
             （含**手动入口三件套**：桌面 知识库体检.lnk → 启动-体检.bat → 本文件）

为什么 all 要跑两遍 refresh
--------------------------
体检里有一项是「工作台是否比 md 旧」。如果先体检再刷新，体检必然误报一条
过期——那是顺序造成的假 error，不是库坏了（2026-11-05 之前就这么错了，靠事后
补跑掩盖）。所以顺序是：

    refresh ①  →  lint  →  refresh ②

① 让体检看到的工作台是新的（不误报）；lint 落盘结论；② 把结论回填进界面。
两遍 build_cyber 各约 1 秒，换来的是「跑完一次 all，界面和结论都是本轮」。

可选参数
--------
    --daily  定时任务用：周日自动升级为全量，其余日子轻量
    --full   强制全量（额外跑跨页数字一致性 / 依赖清单 / 未提交改动三项）
    不带参数 = 人工跑，轻量

退出码
------
    0 = 全绿；1 = 有 error（或某个子步骤失败）。体检退出码是唯一判据，
    不要看输出里有没有"通过"两个字。
"""
import os
import re
import subprocess
from urllib.parse import unquote
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import kb_core  # noqa: E402  （数据层同时是路径的唯一出处）
# 2026-11-08 知识库迁到桌面根：`dirname(ROOT)` 不再是产出区，改认 kb_core 的显式定义。
APPROOT = kb_core.OUTPUT_AREA
WORKBENCH = kb_core.WORKBENCH   # 2026-11-06 复查：目录名只在 kb_core 写一次
BUILD = os.path.join(WORKBENCH, "build_cyber.py")
CHECK = os.path.join(HERE, "check_kb.py")
ROTATE = os.path.join(HERE, "rotate_log.py")
PY = sys.executable

# 手动入口三件套：桌面 .lnk → _tools\启动-体检.bat → 本文件。
# 2026-11-06 三模块入口整合新增：这三件都**不在库内**（前两件在桌面与库根），
# 原来是 doctor 的盲区——快捷方式被删、被改指向、bat 里 python 路径写错，
# doctor 照样报「三模块入口齐全」。
BAT = os.path.join(HERE, "启动-体检.bat")
DESKTOP = os.path.join(os.path.expanduser("~"), "Desktop")
MANUAL_LNK = os.path.join(DESKTOP, "知识库体检.lnk")
WB_LNK = os.path.join(DESKTOP, "赛博工作台.lnk")

USAGE = __doc__.split("子命令")[0].strip()


def _run(path, args=(), title=""):
    """跑一个子步骤。判据落在退出码上，不看输出里有没有'成功'字样。"""
    if not os.path.exists(path):
        print("  [FAIL] 找不到 %s" % path)
        return 1
    if title:
        # flush：子进程输出直接写 stdout，父进程这几行不 flush 会被排到全部输出之后，
        # 看起来像"最后才刷新工作台"。第一次跑就这样，日志顺序比日志内容更容易骗人。
        print("\n== %s ==" % title, flush=True)
    proc = subprocess.run([PY, path] + list(args))
    return proc.returncode


def cmd_refresh():
    return _run(BUILD, title="刷新工作台")


def cmd_lint(mode="manual"):
    return _run(CHECK, ["--mode", mode], title="体检")


def cmd_rotate(extra=()):
    """log.md 轮转。默认不跑——它改的是控制面文件，不该在收尾里顺手改。

    什么时候跑：`check_log()` 会在 log.md 超 96 KB 时给一条 warning，按提示跑一次即可。
    """
    return _run(ROTATE, list(extra), title="轮转日志")


def cmd_all(mode="manual"):
    """refresh → lint → refresh。

    退出码：0 = 全绿；1 = 任一段失败。2026-11-06 前这里是 `rc |= xxx`，
    位或会把「刷新返回 2、体检返回 1」加成 3——文档却只承诺 0/1，
    调用方按 1 判断失败就漏了。现在只归一到 0/1，并说清是哪一段挂的。
    """
    bad = []
    if cmd_refresh():                       # ① 先让产物是新的
        bad.append("刷新工作台")
    lint_rc = cmd_lint(mode)                # 体检（会读产物、写结论）
    if lint_rc:
        bad.append("体检")
    if cmd_refresh():                       # ② 把本轮结论回填进界面
        bad.append("刷新工作台（回填结论）")
    if bad:
        print("\n未通过：%s 失败，按上面的 [ERR ] 逐条修。" % "、".join(bad))
        return 1
    print("\n全部通过。")
    return 0


def cmd_status():
    """一行现状。只读，不改任何文件。"""
    import datetime
    import kb_core

    snap = kb_core.snapshot()
    pages = snap["pages"]
    proj = [p for p in pages if p["g"] == "projects"]
    lines = snap["lines"]

    print("库      %d 页 / %d 条目标线 / %d 个项目档案" % (len(pages), len(lines), len(proj)))

    if os.path.exists(kb_core.CYBER):
        size = os.path.getsize(kb_core.CYBER) / 1024.0
        mtime = os.path.getmtime(kb_core.CYBER)
        newest = kb_core.newest_mtime(pages)
        lag = int(newest - mtime)
        print("工作台  %.0f KB · 生成于 %s · %s" % (
            size,
            datetime.datetime.fromtimestamp(mtime).strftime("%m-%d %H:%M"),
            "比库新" if lag <= 0 else "比库旧 %d 秒（跑 kb.py refresh）" % lag))
    else:
        print("工作台  不存在（跑 kb.py refresh）")

    lint = snap["lint"]
    if not lint:
        print("体检    从未跑过（跑 kb.py lint）")
    else:
        linkage = lint.get("linkage") or []
        bad = [x for x in linkage if not x.get("ok")]
        print("体检    %s（%s）· %d error / %d warning · 联动 %d/%d%s" % (
            lint.get("ran_at", "?"), lint.get("mode", "?"),
            len(lint.get("errors") or []), len(lint.get("warns") or []),
            len(linkage) - len(bad), len(linkage),
            "" if not kb_core.lint_is_stale(lint) else " · 已过期"))
        for x in bad:
            print("          ✗ %s %s —— %s" % (x.get("id"), x.get("name"), x.get("detail")))

    try:
        import check_links
        d = check_links.detect()
        print("链接    %s · %s" % (d["overallLabel"], d["summary"]))

    except Exception as exc:
        print("链接    检测失败：%s" % exc)

    # 本周自检：从 00-铁律「自检九问」里按 ISO 周轮换一条。不存状态、不加字段——
    # 周数就是索引，换周自动换句。放在 status 里是因为它每次收尾都会被看到（必经路径）。
    try:
        q = _week_question()
        if q:
            print("自检    %s" % q)
    except Exception:
        pass
    return 0


def _week_question():
    """取「自检九问」里本周那一条。读不到就返回空串（宁可不显示，也不瞎猜）。"""
    import datetime
    p = os.path.join(kb_core.EXPERIENCE, "00-铁律.md")
    if not os.path.exists(p):
        return ""
    t = kb_core.read(p)
    if "## 自检九问" not in t:
        return ""
    seg = t.split("## 自检九问", 1)[1].split("\n## ", 1)[0]
    qs = [m.group(2).strip() for m in re.finditer(r"^(\d+)\. (.+)$", seg, re.M)]
    if not qs:
        return ""
    i = datetime.date.today().isocalendar()[1] % len(qs)
    q = qs[i].replace("**", "").replace("`", "")
    return "本周自检（铁律 %d）%s" % (i + 1, q)


def _pad(s, width=20):
    """按显示宽度补空格（中文算 2 格），否则中文标签的行永远对不齐。"""
    w = sum(2 if ord(c) > 0x7F else 1 for c in s)
    return s + " " * max(1, width - w)


def _lnk_candidates(path):
    """从 .lnk 二进制里抠出候选路径。**不依赖 COM**——本机两个宿主的 COM 实例化
    都被安全策略拦（2026-11-06 复查实测），所以只能读字节。

    .lnk 的目标路径按 ANSI(GBK) 与 UTF-16LE 各存一份，这里几种编码都试。
    """
    try:
        raw = open(path, "rb").read()
    except OSError:
        return []
    out = []
    pat = re.compile(r"[A-Za-z]:\\[^\x00-\x1f\"<>|*?\r\n]{3,140}")
    for enc in ("utf-16-le", "gbk", "utf-8"):
        txt = raw.decode(enc, "ignore")
        for hit in pat.findall(txt):
            if hit not in out:
                out.append(hit)
        # Chromium 的 --app="file:///..." 参数会把路径百分号编码，明文里搜不到中文名。
        # 解一次码才能比对"这个 lnk 到底打开哪个文件"（2026-11-06 实测：工作台按钮就是这种）。
        for m in re.finditer(r"file:///[^\"'\s<>|]{4,300}", txt):
            hit = unquote(m.group(0))
            if hit not in out:
                out.append(hit)
    return out


def _entry_points():
    """手动入口三件套：桌面 .lnk → 启动-体检.bat → kb.py。只读。

    2026-11-06 三模块入口整合新增。原来 doctor 只验「库内文件在不在」，
    而人实际按的那个按钮在桌面、在库外——快捷方式被删、被改指向，或 bat 里的
    python 路径写错，doctor 一律照报「三模块入口齐全」。这正是 E17（lnk 属性
    读回全对、双击却没反应）能藏这么久的土壤：没有任何检查看这一层。
    """
    ok = True
    rows = []          # (label, good, detail)

    if not os.path.exists(BAT):
        rows.append(("启动-体检.bat", False, "不存在 —— 桌面入口的第一个断点"))
        ok = False
    else:
        raw = open(BAT, "rb").read()
        try:
            txt = raw.decode("gbk")          # 本机 bat 存的是 GBK
        except UnicodeDecodeError:
            txt = raw.decode("utf-8", "replace")
        m = re.search(r'"([^"]+\.py)"', txt)
        target = (m.group(1) if m else "").strip()
        if not target:
            rows.append(("启动-体检.bat", False, "里面找不到 .py 路径"))
            ok = False
        elif not os.path.exists(target):
            rows.append(("启动-体检.bat", False, "指向的脚本不存在：%s" % target))
            ok = False
        elif os.path.normcase(target) != os.path.normcase(os.path.join(HERE, "kb.py")):
            rows.append(("启动-体检.bat", False, "调的不是 kb.py：%s" % target))
            ok = False
        else:
            rows.append(("启动-体检.bat", True, "→ kb.py"))

    # 2026-11-06 复查：原来只验 .lnk **存在**，docstring 却说已经修了「被改指向」——
    # 代码和注释各说一套。现在按目标特征串验：体检按钮必须提到 `启动-体检.bat`，
    # 工作台按钮必须提到 `赛博工作台.html`（用什么浏览器打开不管，那是用户偏好）。
    for lnk, label, must in ((MANUAL_LNK, "桌面·知识库体检", "启动-体检.bat"),
                             (WB_LNK, "桌面·赛博工作台", "赛博工作台.html")):
        if not os.path.exists(lnk):
            # 桌面快捷方式是可选入口；核心链路是 启动-体检.bat → kb.py。
            # 没建不算故障，安装器加 -NoShortcut 时本来就不会建。
            rows.append((label, True, "未创建（可选；安装器默认会建）"))
            continue
        cands = _lnk_candidates(lnk)
        if any(os.path.basename(c.replace("/", "\\")).lower() == must.lower() for c in cands):
            rows.append((label, True, "→ %s" % must))
            continue
        if cands:
            rows.append((label, False, "指向的不是 %s（读到的目标：%s）—— 删除后重跑安装器"
                         % (must, os.path.basename(cands[0]))))
            ok = False
        else:
            # 解析不出任何路径时不硬判死：说清「只验了存在」，别制造假 MISS
            rows.append((label, True, "lnk 在；目标无法解析，仅验存在"))

    print("  ── 手动入口（桌面 → bat → kb.py）──")
    for label, good, detail in rows:
        print("  %s%s  %s" % (_pad(label, 18), "OK  " if good else "MISS", detail))
    return ok


def cmd_doctor():
    """三模块入口健康检查：文件在不在、能不能 import、数据采不采得到、手动入口通不通。只读。"""
    import importlib

    print("doctor：%s" % ROOT)
    ok = True
    files = [
        ("库·总目录", kb_core_path("index.md")),
        ("库·规则", kb_core_path("AGENTS.md")),
        ("库·日志", kb_core_path("log.md")),
        ("体检·检查器", CHECK),
        ("体检·状态口径", os.path.join(HERE, "kb_status.py")),
        ("体检·链接检测", os.path.join(HERE, "check_links.py")),
        ("数据层", os.path.join(HERE, "kb_core.py")),
        ("工作台·生成器", BUILD),
        ("工作台·数据适配", os.path.join(WORKBENCH, "_cyber_data.py")),
        ("工作台·产物", os.path.join(WORKBENCH, "赛博工作台.html")),
    ]
    for label, p in files:
        exists = os.path.exists(p)
        ok = ok and exists
        print("  %s%s  %s" % (_pad(label, 16), "OK  " if exists else "MISS", os.path.basename(p)))

    ok = _entry_points() and ok

    for mod in ("kb_core", "kb_status", "check_kb", "check_links"):
        try:
            importlib.import_module(mod)
            print("  %sOK   可导入" % _pad("import " + mod, 16))
        except Exception as exc:
            ok = False
            print("  %-16s FAIL %s" % ("import " + mod, exc))

    try:
        import kb_core
        pages = kb_core.collect_pages()
        lines = kb_core.parse_lines()
        print("  %sOK   %d 页 / %d 线" % (_pad("采集", 16), len(pages), len(lines)))
        if not pages:
            ok = False
        if not lines:
            ok = False
    except Exception as exc:
        ok = False
        print("  %-16s FAIL %s" % ("采集", exc))

    print("结论：%s" % ("三模块入口齐全" if ok else "有缺失，见上面的 MISS / FAIL"))
    return 0 if ok else 1


def kb_core_path(rel):
    return os.path.join(ROOT, rel)


def resolve_mode(argv):
    """决定本轮体检的档位。

    2026-11-06 前 `--daily` / `--full` 只是被写进 `_lint_result.json`，**没有任何分支**，
    所以文档里的「周日自动升级全量」在代码里不存在——三个档位跑的是同一套检查。
    现在 full 真的多跑三项：跨页数字一致性、依赖清单、未提交改动。

        --full   强制全量
        --daily  定时任务用：周日自动升级为 full，其余日子轻量
        --mode X 直接指定 manual / daily / full（2026-11-08 加：原来 `--mode daily` 会被静默忽略，
                 命令看起来跑成功了，实际跑的是 manual——正是本库最怕的那种"参数没生效还不报错"）
        默认     人工跑，轻量
    """
    if "--mode" in argv:
        i = argv.index("--mode")
        v = argv[i + 1].lower() if i + 1 < len(argv) else ""
        if v not in ("manual", "daily", "full"):
            raise SystemExit("--mode 只接受 manual / daily / full，收到：%r" % v)
        return v
    if "--full" in argv:
        return "full"
    if "--daily" in argv:
        import datetime
        return "full" if datetime.date.today().weekday() == 6 else "daily"
    return "manual"


def main(argv):
    cmd = (argv[1] if len(argv) > 1 else "all").lower()
    mode = resolve_mode(argv)
    if cmd in ("all", "-a"):
        return cmd_all(mode)
    if cmd == "refresh":
        return cmd_refresh()
    if cmd == "lint":
        return cmd_lint(mode)
    if cmd == "rotate":
        return cmd_rotate(argv[2:])
    if cmd == "status":
        return cmd_status()
    if cmd == "doctor":
        return cmd_doctor()
    print(USAGE)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
