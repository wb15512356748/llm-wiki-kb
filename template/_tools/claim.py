"""项目级开工占位（claim）：多 agent 处理同一个项目时的串行闸门。

为什么不是一句规则就算：实测过三种做法（2026-11-08，四组并发用例）
  · 朴素「读 _状态.md → 判断空 → 写」：两个 agent 都读到「空」，后写的直接覆盖
    先写的，谁独占取决于毫秒级时序，不可靠。
  · 原子创建锁文件、没有超时：抢写确实只剩一个能进，但持有者一崩溃就永久死锁——
    实测 12 分钟前留下的锁，后来的 agent 永远接不了手。
  · 原子创建 + 超时接管：两个问题都没有。就是本脚本的做法。

为什么不靠 agent 自觉：agent 不会自己去写 O_CREAT|O_EXCL，也不会算超时。
把判断塞进一条命令，agent 只要看退出码。

用法：
  python claim.py <项目目录>                  抢占（agent 名必填，见下）
  python claim.py <项目目录> --as wb           指定 agent 名
  python claim.py <项目目录> --status          只看谁占着，不抢（无需署名）
  python claim.py <项目目录> --release         释放（只有持有者能释放）
  python claim.py <项目目录> --release --force 强制释放（锁卡死时人工用，无需署名）

退出码：0 = 可以开工 / 操作成功；1 = 被拒（有人在做）；2 = 参数或路径问题

署名是强制的：没有 --as、也没有 CLAIM_AGENT 环境变量时直接报错，
不再静默回退到系统用户名。原因——多个 agent 在同一台机器上跑，回退成
系统用户名之后，「谁在做」这个信息就彻底失效了，而它正是这个锁存在的理由。
自动任务里请设 CLAIM_AGENT=wb 之类，别再靠 USERNAME。

_状态.md 同步（2026-11-08 加）：抢锁 / 接管 / 释放时自动改「正在做」那一行。
此前锁由脚本维护、`_状态.md` 要人手填，两者必然不同步——实测锁被占时
「正在做」还写着「空」。现在一条命令同时维护两个面，人不可能忘。

结果留痕（2026-11-30 加）：每次抢 / 接管 / 被拒 / 释放都往 `_tools/_claim_history.jsonl`
追加一行。此前「被拒」只 print，磁盘上不留任何痕迹，于是「第二个客户端的退出码是 1」
只能靠当时屏幕截图——待决 #1 就卡在这个「验不了」上。留痕是取证，不是闸门：
写失败不影响退出码，行为与从前完全一致。
"""
import io
import os
import sys
import json
import datetime

LOCK_NAME = "_状态.lock"
DEFAULT_TIMEOUT_MIN = 30
HISTORY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_claim_history.jsonl")


def record(agent, proj, result, code, holder=""):
    """追加一条取证记录。失败静默——留痕不该影响能不能开工。"""
    try:
        rec = {
            "ts": datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            "agent": agent or "",
            "proj": proj,
            "result": result,
            "exit": code,
            "holder": holder or "",
        }
        with io.open(HISTORY_PATH, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def lock_path(proj):
    return os.path.join(proj, LOCK_NAME)


def read_lock(p):
    try:
        with io.open(p, encoding="utf-8") as f:
            raw = f.read().strip()
    except Exception:
        return None, None
    parts = raw.split()
    if len(parts) < 2:
        return raw or "?", None
    holder = parts[0]
    try:
        ts = datetime.datetime.strptime(parts[1], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        ts = None
    return holder, ts


def minutes_since(ts):
    if ts is None:
        return None
    return (datetime.datetime.now() - ts).total_seconds() / 60.0


STATE_NAME = "_状态.md"


def sync_state(proj, agent=None, clear=False):
    """把 claim 的动作同步进 _状态.md 的「正在做」那一行。

    只改这一行，其余原样保留。同步失败**不影响开工**——锁才是闸门，
    状态文件是给人看的；因为一个给人看的文件写不进去就不让人干活，是本末倒置。
    但失败要出声，否则就成了"以为同步了其实没有"。
    """
    p = os.path.join(proj, STATE_NAME)
    if not os.path.isfile(p):
        print("提醒：%s 不存在，「正在做」没同步。锁已拿到，可以开工，但接手的人看不到。"
              % STATE_NAME)
        return False
    try:
        with io.open(p, encoding="utf-8", newline="") as f:
            lines = f.readlines()
    except Exception as e:
        print("提醒：%s 读不了（%s），「正在做」没同步。" % (STATE_NAME, e))
        return False

    nl = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
    if clear:
        new = "正在做：空"
    else:
        new = ("正在做：%s 开工于 %s（任务说明补在这行后面）"
               % (agent, datetime.datetime.now().strftime("%Y-%m-%d %H:%M")))

    prev, hit = "", False
    for i, line in enumerate(lines):
        if line.lstrip().startswith("正在做："):
            prev = line.strip()
            indent = line[:len(line) - len(line.lstrip())]
            lines[i] = indent + new + nl
            hit = True
            break
    if not hit:
        print("提醒：%s 里没有「正在做：」这一行，「正在做」没同步（四行格式见库根 AGENTS.md）。"
              % STATE_NAME)
        return False
    if not clear and prev and "空" not in prev:
        print("注意：原来写着「%s」，已被本次覆盖。若是别人没收工，先确认再接。"
              % prev[:60])
    try:
        with io.open(p, "w", encoding="utf-8", newline="") as f:
            f.writelines(lines)
    except Exception as e:
        print("提醒：%s 写不进去（%s），「正在做」没同步。" % (STATE_NAME, e))
        return False
    return True


def do_claim(proj, agent, timeout):
    lp = lock_path(proj)
    try:
        fd = os.open(lp, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        holder, ts = read_lock(lp)
        age = minutes_since(ts)
        if age is not None and age > timeout:
            os.remove(lp)
            fd = os.open(lp, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("%s %s" % (agent, datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")))
            print("接管成功：%s 的锁已过期（%.0f 分钟 > %d 分钟上限），现由 %s 持有。"
                  % (holder, age, timeout, agent))
            record(agent, proj, "takeover", 0, holder)
            sync_state(proj, agent=agent)
            print("记得在 _状态.md 里记一笔「接管了 %s 的锁」，别让人以为是它自己收的工。" % holder)
            return 0
        left = "未知" if age is None else "%.0f" % (timeout - age)
        print("被拒：%s 正在做（%.0f 分钟前声明），剩余 %s 分钟才超时。"
              % (holder, age if age is not None else -1, left))
        print("现在只能读，不要写。要接手就等它释放，或者让人确认后跑 --release --force。")
        record(agent, proj, "rejected", 1, holder)
        print("（本次被拒已记进 _tools/_claim_history.jsonl，事后可查是谁、几点、哪个项目）")
        return 1
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("%s %s" % (agent, datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")))
    print("拿到锁：%s 现在独占这个项目。可以开工。" % agent)
    record(agent, proj, "granted", 0)
    sync_state(proj, agent=agent)
    print("干完必须跑 --release，否则下一个人要等 %d 分钟才能接管。" % timeout)
    return 0


def do_release(proj, agent, force):
    lp = lock_path(proj)
    if not os.path.exists(lp):
        print("没有锁，无需释放。")
        return 0
    holder, ts = read_lock(lp)
    if not force and holder != agent:
        print("拒绝：锁在 %s 手上，不是 %s。确认它已经收工再跑 --release --force。"
              % (holder, agent))
        record(agent, proj, "release_refused", 1, holder)
        return 1
    os.remove(lp)
    sync_state(proj, clear=True)
    record(agent, proj, "released_force" if force else "released", 0, holder)
    print("锁已释放（原持有者：%s）。" % holder)
    return 0


def do_status(proj, timeout):
    lp = lock_path(proj)
    if not os.path.exists(lp):
        print("空闲：没人占。")
        return 0
    holder, ts = read_lock(lp)
    age = minutes_since(ts)
    if age is None:
        print("占着：%s（时间戳读不出来，可能是手写的）" % holder)
    elif age > timeout:
        print("占着但已过期：%s，%.0f 分钟前（上限 %d），可以 --release --force 或直接抢占。"
              % (holder, age, timeout))
    else:
        print("占着：%s，%.0f 分钟前声明，剩 %.0f 分钟超时。"
              % (holder, age, timeout - age))
    return 0


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = [a for a in sys.argv[1:] if a.startswith("--")]
    if not args:
        print(__doc__)
        return 2

    proj = os.path.abspath(args[0])
    if not os.path.isdir(proj):
        print("路径不存在：%s" % proj)
        return 2

    agent = os.environ.get("CLAIM_AGENT") or ""
    timeout = DEFAULT_TIMEOUT_MIN
    for f in flags:
        if f.startswith("--as="):
            agent = f.split("=", 1)[1]
        elif f.startswith("--timeout="):
            try:
                timeout = int(f.split("=", 1)[1])
            except ValueError:
                pass
    if "--as" in sys.argv:
        i = sys.argv.index("--as")
        if i + 1 < len(sys.argv):
            agent = sys.argv[i + 1]

    if "--status" in flags:
        return do_status(proj, timeout)
    if "--release" in flags:
        force = "--force" in flags
        if not force and not agent:
            print("拒绝：--release 需要署名（--as <名字> 或 CLAIM_AGENT），否则无法确认你是不是持有者。")
            print("如果确认持有者已经不在了，用 --release --force。")
            return 2
        return do_release(proj, agent, force)
    if not agent:
        print("拒绝：抢锁必须署名。用 --as <名字>，或设 CLAIM_AGENT 环境变量。")
        print("为什么不回退到系统用户名：四家 agent 同机运行，回退后全叫同一个名字，")
        print("「谁在做」就失效了——而那是这个锁存在的理由。")
        print("例：python claim.py <项目目录> --as trae")
        return 2
    return do_claim(proj, agent, timeout)


if __name__ == "__main__":
    sys.exit(main())
