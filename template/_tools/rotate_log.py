# -*- coding: utf-8 -*-
"""log.md 轮转：把最老的条目按月搬进 `log/YYYY-MM.md`，`log.md` 只留最近若干条。

为什么需要
----------
`log.md` 是**控制面文件**，不是正文：claim 协议要求每个 agent 在写入前先读它。
2026-11-06 实测 130 条 / 125 KB，每轮开工的固定成本全压在一个只增不减的文件上；
而工作台只内嵌最后 30 条，前面 100 条对界面没有价值，只对"能不能回去查"有价值。

规则
----
- 触发：`log.md` 超过 96 KB（与 `check_kb.LOG_MAX_BYTES` 同一个数）或条目超过 200 条
- 保留：最近 45 条留在 `log.md`；其余按**条目自身日期**的月份分卷
- 只搬不改：条目逐字不动，只换文件；`log.md` 头部加一行索引指向分卷
- 幂等：不满足触发条件就什么都不做，退出码 0
- 判据：**读回文件逐条比对**（分卷 + log.md 两侧），不一致就中止；log.md 可从
  `_backup/<日期>/log轮转/log.md` 还原。原实现拿「切片之和 == 原列表」当守恒判据，
  那由构造决定、永远为真，等于没检查（2026-11-06 复查修）

用法
----
    python _tools\\rotate_log.py            # 正常轮转
    python _tools\\rotate_log.py --dry-run  # 只看会搬什么
    python _tools\\rotate_log.py --keep 60  # 改保留条数

和体检的关系
------------
`check_log()` 只看 `log.md`（当前条目的格式）；需要**历史**的检查
（`check_decision_records` 里的历史 query 落点核对）走 `kb_core.all_log_text()`，
会自动读上分卷——否则轮转当天就会误报「从没归档过」。
"""
import io
import os
import re
import shutil
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import kb_core  # noqa: E402

LOG = kb_core.LOG
ARCHIVE_DIR = kb_core.LOG_ARCHIVE_DIR
LOG_MAX_BYTES = 96 * 1024
KEEP = 45
KEEP_MAX = 200

ENTRY_RE = re.compile(r"(?m)^## \[(\d{4}-\d{2})-(\d{2})\] ")
INDEX_RE = re.compile(r"(?m)^> 更早条目：.*\n?")


def split_entries(text):
    """→ (head, [entry_text, ...])。entry 从 `## [` 开始，到下一个 `## [` 前为止。"""
    starts = [m.start() for m in ENTRY_RE.finditer(text)]
    if not starts:
        return text, []
    head = text[:starts[0]]
    bounds = starts + [len(text)]
    return head, [text[bounds[i]:bounds[i + 1]] for i in range(len(starts))]


def _verify_archives(by_month):
    """读回每个分卷，确认本次搬出的条目逐条都在里面。

    返回不一致的描述，空串表示通过。**只比"最后 N 条"**：分卷是追加写的，
    本次搬出的必然落在末尾；比整份会把历史条目也算进来，一旦历史有差异就误报。
    """
    for month, entries in sorted(by_month.items()):
        path = os.path.join(ARCHIVE_DIR, month + ".md")
        if not os.path.exists(path):
            return "分卷不存在：%s" % os.path.relpath(path, ROOT)
        _h, have = split_entries(io.open(path, encoding="utf-8", newline="").read())
        tail = [x.rstrip("\n") for x in have[-len(entries):]]
        want = [x.rstrip("\n") for x in entries]
        if tail != want:
            return "%s 里最后 %d 条与本次搬出的对不上" % (month, len(entries))
    return ""


def entry_month(entry):
    """条目所属月份 `YYYY-MM`。正则第一个组就是它——2026-11-06 首版写成了
    `%s-%s % (组1, 组2)`，结果产出 `log/2026-11-03.md` 这种按天分卷的文件名。"""
    m = ENTRY_RE.match(entry)
    return m.group(1) if m else None


def archive_header(month):
    return ("# log 归档 · %s\n\n"
            "> 由 `_tools/rotate_log.py` 从 `log.md` 搬出，**只搬不改**，条目内容逐字未动。\n"
            "> 查历史直接在本文件 grep：`grep \"^## \\[2026-11\" log\\%s.md`。\n\n"
            % (month, month))


def main(argv):
    dry = "--dry-run" in argv
    keep = KEEP
    if "--keep" in argv:
        i = argv.index("--keep")
        if i + 1 < len(argv):
            keep = max(1, int(argv[i + 1]))

    if not os.path.exists(LOG):
        print("log.md 不存在，无需轮转")
        return 0
    text = io.open(LOG, encoding="utf-8", newline="").read()
    size = len(text.encode("utf-8"))
    head, entries = split_entries(text)

    trigger = size > LOG_MAX_BYTES or len(entries) > KEEP_MAX
    print("现状：%.1f KB / %d 条（触发线 %d KB 或 %d 条，保留最近 %d 条）"
          % (size / 1024.0, len(entries), LOG_MAX_BYTES // 1024, KEEP_MAX, keep))
    if not trigger:
        print("未到触发线，什么都不做。")
        return 0
    if len(entries) <= keep:
        print("条目数不超过保留数，未到需要轮转的程度。")
        return 0

    moved, kept = entries[:-keep], entries[-keep:]
    moved_bytes = sum(len(e.encode("utf-8")) for e in moved)
    print("将搬出 %d 条（%.1f KB），保留 %d 条"
          % (len(moved), moved_bytes / 1024.0, len(kept)))

    by_month = {}
    for e in moved:
        by_month.setdefault(entry_month(e), []).append(e)
    for month in sorted(by_month):
        print("  → log/%s.md：%d 条" % (month, len(by_month[month])))

    if dry:
        print("（--dry-run，未写任何文件）")
        return 0

    # ---------- 写之前先备份：log.md 是全库唯一的证据链 ----------
    # 2026-11-06 复查加。原来是直接 `open(LOG, "w")` 覆盖，没有备份、也没有回滚路径，
    # 而"改既有文件前先备份原件"是红线第一条。备份按新布局落 `_backup/<日期>/log轮转/`。
    stamp = time.strftime("%Y-%m-%d")
    bak_dir = os.path.join(kb_core.ROOT, "_backup", stamp, "log轮转")
    os.makedirs(bak_dir, exist_ok=True)
    bak = os.path.join(bak_dir, "log.md")
    shutil.copy2(LOG, bak)
    print("已备份原 log.md → %s" % os.path.relpath(bak, kb_core.ROOT))

    os.makedirs(ARCHIVE_DIR, exist_ok=True)
    for month in sorted(by_month):
        path = os.path.join(ARCHIVE_DIR, month + ".md")
        exists = os.path.exists(path)
        with io.open(path, "a", encoding="utf-8", newline="") as f:
            if not exists:
                f.write(archive_header(month))
            for e in by_month[month]:
                f.write(e if e.endswith("\n") else e + "\n")
        print("  已追加 %s（%d 条）" % (os.path.relpath(path, ROOT), len(by_month[month])))

    # 判据①：搬出去的条目必须**逐条**出现在分卷里（读回文件比对，不是算总和）
    # 2026-11-06 复查：原来那条"字节守恒"是 `entries[:-keep] + entries[-keep:] == entries`
    # 的恒等式——由切片构造决定，永远为真，等于没检查。真判据只能读回文件比。
    bad = _verify_archives(by_month)
    if bad:
        print("[ERR] 分卷校验失败：%s —— 已写进分卷的内容不回滚（只搬不改，多了就是多了），"
              "log.md 未动，请人工核对" % bad)
        return 1

    # 索引行：先删旧的同类行，保证幂等
    clean_head = INDEX_RE.sub("", head).rstrip("\n")
    index = "> 更早条目：" + "、".join(
        "`log/%s.md`（%d 条）" % (m, len(by_month[m])) for m in sorted(by_month))
    new_text = clean_head + "\n" + index + "\n\n" + "".join(kept)

    io.open(LOG, "w", encoding="utf-8", newline="").write(new_text)

    # 判据②：读回 log.md，保留的那几条必须逐条相同；不对就从备份还原
    _h, back = split_entries(io.open(LOG, encoding="utf-8", newline="").read())
    if [x.rstrip("\n") for x in back] != [x.rstrip("\n") for x in kept]:
        shutil.copy2(bak, LOG)
        print("[ERR] 读回 log.md 的保留条目与预期不一致（%d vs %d），已从备份还原。"
              % (len(back), len(kept)))
        return 1

    print("已写 log.md：%.1f KB → %.1f KB（保留 %d 条，逐条读回校验通过）"
          % (size / 1024.0, len(new_text.encode("utf-8")) / 1024.0, len(kept)))
    print("下一步：跑 `kb.py all`（体检会重新校验格式与历史 query 落点）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
