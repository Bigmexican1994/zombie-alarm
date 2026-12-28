"""Blind trials for zombie_alarm.py, and the math on the results.

    python prove.py blind  [--n 60] [--seed 1] [--out DIR] [--avoid-quarter]
    python prove.py dose   [--m 40] [--out DIR]
    python prove.py name   [--m 10] [--out DIR]      test VM only, see below
    python prove.py stats  DIR          redo the math from saved results

BLIND: each trial secretly plants one of the bugs in tests/bugs.py, or something innocent, or nothing,
then runs the tool as a separate program that is told nothing. The answer is scored against what was
really planted: it has to say the right KIND, and the programs it names, by id, have to be exactly the
planted ones. Naming one innocent program next to the guilty one is WRONG. Order is shuffled. In every
second trial an innocent, busy bystander runs too, opening and closing bursts of handles.

DOSE: plants a leak that grabs only a share of new programs and runs the 3 second test many times.
If each test program is grabbed independently, the number held out of 6 must follow a binomial
distribution. The observed counts are checked against that.

NAME (test VM only): loads one deliberately broken test driver next to three innocent look-alike
drivers, runs the full doctor, then follows the doctor's own advice to the letter: switch off the
first suspect, run the check, and move down the list until the check turns healthy. Scored on
whether that ends on the planted driver, and in how many steps.

The math is exact (binomial), with no outside libraries.
"""
import argparse
import csv
import json
import math
import os
import random
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(os.path.dirname(HERE), "zombie_alarm.py")
BUGS = os.path.join(HERE, "bugs.py")
sys.path.insert(0, os.path.dirname(HERE))
NO_WINDOW = 0x08000000
CONDS = ["none", "watch-proc", "watch-thread", "watch-side", "own-proc", "own-thread", "own-mixed", "split-proc", "split-thread",
         "one-each", "slow-watch", "half-slow", "slow-beside", "late-beside", "flock-beside", "innocent-parent"]
# Planted DRIVER bugs. Only with --drivers, only in a test VM that has the zleak test drivers
# installed as services (see tests/driver/). They need a Windows in test mode. Never a real PC.
DRIVER_CONDS = ["driver-ref", "driver-d2d", "driver-tag", "driver-handle"]
SERVICE = {"driver-ref": "zleak1", "driver-d2d": "zleak2", "driver-handle": "zleak3", "driver-tag": "zleak4"}
# Innocent look-alikes, loaded the whole time: they watch every program start and clean up properly.
DECOYS = ["zdecoy1", "zdecoy2", "zdecoy3"]
# The fingerprint each planted driver really leaves, so what the doctor may mark TOP SUSPECT:
#   driver-ref, driver-handle: nothing of their own, so nobody may be marked
#   driver-d2d: the D2d tag, which zdecoy2 also knows how to make, so those two and no others
#   driver-tag: its own tag, so itself alone
MAY_BE_TOP = {"driver-ref": set(), "driver-handle": set(), "driver-d2d": {"zleak2.sys", "zdecoy2.sys"}, "driver-tag": {"zleak4.sys"}}
# what the tool must answer for each planted bug: (kind, how), and what the 3 second test must say first
EXPECT = {"none": ("none", ""), "watch-proc": ("program", "process"), "watch-thread": ("program", "thread"),
          "watch-side": ("program", "thread"), "half-slow": ("program", "process"), "slow-beside": ("program", "process"), "late-beside": ("program", "process"),
          "own-proc": ("hoarder", "process"), "own-thread": ("hoarder", "thread"), "own-mixed": ("hoarder", "both"),
          "split-proc": ("program", "process"), "split-thread": ("program", "thread"), "one-each": ("program", "both"), "flock-beside": ("program", "process"),
          "slow-watch": ("slow", "process"), "innocent-parent": ("unclear", "pile"),
          "driver-ref": ("driver", "reference"), "driver-d2d": ("driver", "reference"), "driver-tag": ("driver", "reference"),
          "driver-handle": ("driver", "handle")}
NOT_A_LEAK = {"none", "own-proc", "own-thread", "own-mixed", "innocent-parent"}       # new programs vanish: "healthy" first
# the name each possible answer goes by in the tables (the two reference drivers get the same quick answer)
ANSWER = {("none", ""): "none", ("program", "both"): "one-each", ("program", "process"): "watch-proc", ("program", "thread"): "watch-thread",
          ("hoarder", "process"): "own-proc", ("hoarder", "thread"): "own-thread", ("hoarder", "both"): "own-mixed",
          ("slow", "process"): "slow-watch", ("unclear", "pile"): "pile, unnamed",
          ("driver", "reference"): "driver-ref", ("driver", "handle"): "driver-handle"}


# ----------------------------------------------------------------------------- exact binomial math
def binom_pmf(k, n, p):
    if p <= 0:
        return 1.0 if k == 0 else 0.0
    if p >= 1:
        return 1.0 if k == n else 0.0
    return math.exp(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1) + k * math.log(p) + (n - k) * math.log(1 - p))


def binom_tail_ge(k, n, p):
    """P(X >= k) for X ~ Binomial(n, p)."""
    return sum(binom_pmf(i, n, p) for i in range(k, n + 1))


def _solve(f, target):
    lo, hi = 0.0, 1.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if f(mid) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def lower_bound(k, n, conf=0.95):
    """Clopper-Pearson: the smallest true success rate that would still give k or more out of n
    at least (1 - conf) of the time. One sided, exact."""
    if k == 0:
        return 0.0
    return _solve(lambda p: binom_tail_ge(k, n, p), 1 - conf)


def upper_bound(k, n, conf=0.95):
    """The largest true rate that would still give k or fewer out of n at least (1 - conf) of the time."""
    if k == n:
        return 1.0
    return _solve(lambda p: -(1 - binom_tail_ge(k + 1, n, p)), -(1 - conf))


# ----------------------------------------------------------------------------- running things
def guard(avoid_quarter):
    """Never run during a game or a full screen app: wait for it to end. Optionally stay clear of each quarter hour."""
    import zombie_alarm as z
    import re
    for minute in range(241):
        names = [n.lower() for n in z.live().values()]
        if not (any(n == "cod.exe" or re.match(r"^cod\d+-cod\.exe$", n) for n in names) or z._user_is_busy()):
            break
        if minute == 240:
            return "a game or full screen app has been running for four hours"
        if not minute:
            print("waiting: a game or full screen app is running", flush=True)
        time.sleep(60)
    if avoid_quarter:
        t = time.localtime()
        s = (t.tm_min % 15) * 60 + t.tm_sec
        if s > 15 * 60 - 60 or s < 75:
            time.sleep((15 * 60 - s + 75) if s > 75 else (75 - s))
    return ""


def service(name, action):
    """Start or stop a planted test driver. That needs admin, so it is asked for here and ONLY here:
    the tool under test still runs as a normal user. Returns the service state afterwards."""
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Start-Process sc.exe -ArgumentList '%s','%s' -Verb RunAs -Wait -WindowStyle Hidden" % (action, name)],
                   capture_output=True, creationflags=NO_WINDOW)
    q = subprocess.run(["sc.exe", "query", name], capture_output=True, text=True, creationflags=NO_WINDOW).stdout
    return "RUNNING" if "RUNNING" in q else ("STOPPED" if "STOPPED" in q else "?")


ARGS = {"own-proc": "300", "own-thread": "300", "own-mixed": "300", "innocent-parent": "300", "slow-watch": "10", "half-slow": "0.4"}
# Conditions made of two programs. slow-beside: one lets everything go after 10 s and is innocent, the
# other keeps four in ten for good and is the only one to blame.
# late-beside: the same, but the innocent one takes 14 s and the other keeps them all.
# flock-beside: the innocent one keeps 20 programs that it started itself every 20 seconds.
# one-each: one keeps the programs, the other one their threads. Both are to blame.
PAIRS = {"split-proc": [("watch-proc", "1/2"), ("watch-proc", "2/2")], "split-thread": [("watch-thread", "1/2"), ("watch-thread", "2/2")],
         "slow-beside": [("slow-watch", "10"), ("watch-proc", "0.4")],
         "late-beside": [("slow-watch", "14"), ("watch-proc", "1.0")],
         "flock-beside": [("flock", "20"), ("watch-proc", "1.0")],
         "one-each": [("watch-proc", "1.0"), ("watch-thread", "1.0")]}


def first_line(bug, seconds=60):
    """The first line a planted program prints, or "" if it says nothing in time. Never waits forever."""
    got = []
    t = threading.Thread(target=lambda: got.append(bug.stdout.readline()), daemon=True)
    t.start()
    t.join(seconds)
    return got[0] if got else ""


def guilty(cond, ids):
    """The planted programs that have to be named."""
    if cond == "driver-handle":
        return [4]                                      # a correct System id is no innocent name even on a missed trial
    return ids[1:] if cond in ("slow-beside", "late-beside", "flock-beside") else ids


def plant(cond, arg=None):
    """Returns (what to unplant, the ids of the planted programs)."""
    if cond == "none":
        return [], []
    if cond in SERVICE:
        if service(SERVICE[cond], "start") != "RUNNING":
            raise RuntimeError("the test driver %s did not start" % SERVICE[cond])
        return [SERVICE[cond]], []
    todo = PAIRS.get(cond) or [(cond, arg or ARGS.get(cond, "1.0"))]
    bugs, ids = [], []
    try:
        for mode, a in todo:
            bug = subprocess.Popen([sys.executable, BUGS, mode, a], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   text=True, creationflags=NO_WINDOW)
            bugs.append(bug)
            line = first_line(bug)
            if not line.startswith("ARMED"):
                raise RuntimeError("the planted bug did not arm: %r" % line)
            ids.append(int(line.split()[1]))
    except BaseException:                       # a failed second start or Ctrl+C must not leave the first watcher running
        unplant(bugs)
        raise
    return bugs, ids


def unplant(bugs):
    for bug in bugs:
        if isinstance(bug, str):
            if service(bug, "stop") != "STOPPED":
                raise RuntimeError("the test driver %s did not stop" % bug)
        else:
            bug.kill()
            bug.wait()
    time.sleep(1.0)             # give Windows a moment to throw the pile away


def score(cond, ids, j):
    """Right = the 3 second test says the right word, then the right kind, and then exactly the guilty
    programs named. No more, no less. Where nobody can be proven guilty, nobody may be named, and the
    real holder has to be on the list of possible ones that the tool shows."""
    named = [c["pid"] for c in j["culprits"]]
    named += [c["pid"] for c in j.get("slow_holders", [])]
    got = j["kind"], j["how"]
    if cond == "driver-handle":
        who = named == [4]                          # a driver's handles sit in the System process
    elif cond == "slow-watch":
        who = not named or named == ids             # naming the slow one is optional
    elif cond == "innocent-parent":
        who = not named and ids[0] in [m["pid"] for m in j.get("maybe", [])[:8]]        # 8 is what it shows on screen
    elif cond == "none":
        who = not named and not j.get("maybe")      # not even a hint at anybody
    elif cond in SERVICE:
        who = not named                             # nobody may be named
    else:
        who = sorted(named) == sorted(guilty(cond, ids))
    # Six gone followed by 24 held is not a hit for a bug meant to grab every one.
    word = j["test"] == ("healthy" if cond in NOT_A_LEAK else "LEAKING")
    if "n" in j:
        word = word and (j["held"], j["n"]) == ((0, 30) if cond in NOT_A_LEAK else (6, 6))
    shared = cond in ("split-proc", "split-thread", "one-each")
    # "One of these" is not "both". No trial plants a slow watcher alongside an old pile.
    return got, named, word and got == EXPECT[cond] and who and j.get("shared", False) == shared and "slow_holders" not in j


LAST = {"said": ""}       # everything the tool printed the last time it was asked


def ask_tool(*args):
    r = subprocess.run([sys.executable, TOOL] + list(args), capture_output=True, encoding="utf-8", errors="replace",
                       timeout=300, creationflags=NO_WINDOW)
    LAST["said"] = r.stdout + r.stderr
    for line in reversed(r.stdout.splitlines()):
        if line.startswith("JSON "):
            return json.loads(line[5:])
    raise RuntimeError("no verdict from the tool: %s %s" % (r.stdout[-300:], r.stderr[-300:]))


def decoys_up():
    """Load the innocent look-alike drivers (test VM only). Returns the ones that are running."""
    for d in DECOYS:
        if service(d, "start") != "RUNNING":
            raise RuntimeError("the look-alike driver %s did not start" % d)
    return list(DECOYS)


def where(out, extra=""):
    """Write down exactly what was tested, and where: Windows build, Python, and the tool's fingerprint."""
    import hashlib
    import platform
    os.makedirs(out, exist_ok=True)
    digest = hashlib.sha256(open(TOOL, "rb").read()).hexdigest()
    admin = bool(__import__("ctypes").windll.shell32.IsUserAnAdmin())
    text = "TESTED: zombie_alarm.py sha256 %s\nON: Windows %s, Python %s, running as %s, %s" % (
        digest, platform.version(), platform.python_version(), "ADMIN" if admin else "a normal user (no admin)", time.strftime("%Y-%m-%d %H:%M"))
    open(os.path.join(out, "where.txt"), "w", encoding="utf-8").write(text + ("\n" + extra if extra else "") + "\n")


class Noise:
    """Background noise for the naming test: some other program starts and exits about ten times a
    second, the way a busy PC behaves. A leaking driver holds those too, which is what makes it hard."""

    def __init__(self, on):
        self.on, self.stop, self.made = on, threading.Event(), 0

    def _run(self):
        cmd = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "cmd.exe")
        while not self.stop.is_set():
            p = subprocess.Popen([cmd, "/d", "/c", "exit"], creationflags=NO_WINDOW)
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:           # stuck: end our own child, and make no more noise
                p.kill()
                return
            self.made += 1
            time.sleep(0.07)

    def __enter__(self):
        if self.on:
            self.t = threading.Thread(target=self._run, daemon=True)
            self.t.start()
        return self

    def __exit__(self, *a):
        self.stop.set()
        if self.on:
            self.t.join(timeout=15)                     # never wait forever: a planted driver still has to be stopped after this


def eliminate(order):
    """The doctor's own advice, followed to the letter: switch off the first suspect and run the
    check. Healthy means that was the one. If not, switch it back on and try the next.
    Only the test drivers of this repo are ever switched. Any other driver on the list is counted as a
    step and left alone, and a driver that did not really stop proves nothing."""
    ours = set(SERVICE.values()) | set(DECOYS)
    for step, f in enumerate(order, 1):
        svc = f[:-4]
        if svc not in ours or service(svc, "stop") != "STOPPED":
            continue
        if ask_tool("check", "-n", "40", "--json")["test"] == "healthy":
            return f, step
        if service(svc, "start") != "RUNNING":
            raise RuntimeError("the test driver %s did not restart" % svc)
    return "", len(order)


def cmd_name(a):
    """NAMING test (test VM only)."""
    up = decoys_up()
    where(a.out, "INNOCENT LOOK-ALIKE DRIVERS LOADED THE WHOLE TIME: %s" % (", ".join(up) or "none"))
    rng = random.Random(a.seed)
    plan = DRIVER_CONDS * a.m
    rng.shuffle(plan)
    path = os.path.join(a.out, "naming.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["run", "time", "planted", "noise", "kind", "how", "extra_tags", "suspects", "marked_top", "found", "steps", "seconds"])
        for i, cond in enumerate(plan, 1):
            t0 = time.time()
            mine = SERVICE[cond] + ".sys"
            noisy = i % 2 == 0            # every second run has other programs starting in the background
            bug, _ = plant(cond)
            try:
                with Noise(noisy) as nz:
                    j = ask_tool("doctor", "--json")
                # keep every word the doctor said in this run, as evidence
                with open(os.path.join(a.out, "naming-said.txt"), "a", encoding="utf-8") as g:
                    g.write("=== run %d, planted %s (%s), background noise: %s\n%s\n" % (
                        i, cond, mine, ("%d other programs started meanwhile" % nz.made) if noisy else "none", LAST["said"]))
                found, steps = eliminate(j.get("suspects", []))
            finally:
                unplant(bug)
                decoys_up()
            w.writerow([i, time.strftime("%H:%M:%S"), cond, nz.made if noisy else 0, j["kind"], j["how"], " ".join(j.get("extra", [])), " ".join(j.get("suspects", [])),
                        " ".join(j.get("top", [])), found, steps, "%.0f" % (time.time() - t0)])
            f.flush()
            print("%3d/%d  planted %-13s%s -> %s/%s | left behind: %s | marked TOP: %s | switching suspects off found %s in %d step(s) %s" % (
                i, len(plan), mine, " +noise" if noisy else "       ", j["kind"], j["how"], " ".join(j.get("extra", [])) or "nothing", " ".join(j.get("top", [])) or "nobody",
                found or "NOTHING", steps, "ok" if found == mine else "WRONG"), flush=True)
    report_name(a.out)


def report_name(out):
    rows = list(csv.DictReader(open(os.path.join(out, "naming.csv"), encoding="utf-8")))
    if not rows:
        return
    lines = []
    say = lines.append
    try:
        say(open(os.path.join(out, "where.txt"), encoding="utf-8").read().strip())
    except OSError:
        pass
    say("NAMING TEST: one planted driver is loaded next to the innocent look-alikes. The full doctor runs, then its own")
    say("advice is followed to the letter: switch off the first suspect, run the check, go down the list until it turns healthy.")
    say("")
    say("%-14s %5s %9s %9s %9s %9s   %s" % ("planted", "runs", "found it", "marks ok", "1st try", "steps", "what the data proves (95% confidence, exact binomial)"))
    tot_ok = tot_marks = 0
    for c in DRIVER_CONDS:
        rs = [r for r in rows if r["planted"] == c]
        if not rs:
            continue
        mine = SERVICE[c] + ".sys"
        ok = sum(1 for r in rs if r["found"] == mine)
        # the TOP SUSPECT mark is right when it lands only where the fingerprint really points
        marks = sum(1 for r in rs if (r["kind"], r["how"]) == EXPECT[c] and r["suspects"].split()
                    and set(r["marked_top"].split()) <= MAY_BE_TOP[c] and (not MAY_BE_TOP[c] or mine in r["marked_top"].split()))
        first = sum(1 for r in rs if r["found"] == mine and r["steps"] == "1")
        steps = [int(r["steps"]) for r in rs]
        tot_ok += ok
        tot_marks += marks
        say("%-14s %5d %9d %9d %9d %9.1f   ends on the right driver at least %.0f%% of the time" % (
            c, len(rs), ok, marks, first, sum(steps) / float(len(steps)), 100 * lower_bound(ok, len(rs))))
    n = len(rows)
    say("%-14s %5d %9d %9d %19s   ends on the right driver at least %.1f%% of the time" % ("ALL", n, tot_ok, tot_marks, "", 100 * lower_bound(tot_ok, n)))
    say("")
    say("'marks ok' = the TOP SUSPECT mark landed only where the planted fingerprint really points:")
    say("   driver-ref and driver-handle leave nothing of their own behind, so the doctor must mark NOBODY and say so;")
    say("   driver-d2d leaves the D2d tag, which the innocent zdecoy2 can also make, so it may mark those two and no other;")
    say("   driver-tag leaves its own tag, so it must mark that one file and no other.")
    quiet = [r for r in rows if r["noise"] == "0"]
    loud = [r for r in rows if r["noise"] != "0"]

    def good(rs):
        return sum(1 for r in rs if r["found"] == SERVICE[r["planted"]] + ".sys")
    if loud:
        say("Background noise: in %d of the runs another program was starting and exiting the whole time (%d to %d of them per run)." % (
            len(loud), min(int(r["noise"]) for r in loud), max(int(r["noise"]) for r in loud)))
        say("   quiet runs: found it %d of %d | noisy runs: found it %d of %d" % (good(quiet), len(quiet), good(loud), len(loud)))
    sus = sorted({len(r["suspects"].split()) for r in rows})
    if any(SERVICE[r["planted"]] + ".sys" not in r["suspects"].split() for r in rows):
        say("Some lists lacked the planted driver. A guess from those lists could never be right.")
    else:
        say("Suspects listed per run: %s. A blind guess among them would be right on the first try 1 time in %s." % (
            ", ".join(map(str, sus)), sus[0] if len(sus) == 1 else "%d to %d" % (sus[0], sus[-1])))
    wrong = [r for r in rows if r["found"] != SERVICE[r["planted"]] + ".sys"]
    say("Runs that ended on the wrong driver or on none: %d." % len(wrong))
    for r in wrong[:10]:
        say("   run %s planted %s: found %s after %s steps; suspects %s" % (r["run"], r["planted"], r["found"] or "nothing", r["steps"], r["suspects"]))
    text = "\n".join(lines)
    open(os.path.join(out, "naming-report.txt"), "w", encoding="utf-8").write(text + "\n")
    print("\n" + text)


def blind_plan(a):
    rng = random.Random(a.seed)
    plan = CONDS * a.n
    rng.shuffle(plan)
    if a.drivers:
        # Start on a fresh restart. A driver leaves a pile that changes the overall verdict
        # whenever new programs go away, including slow-watch. Keep its LEAKING first test.
        clean = NOT_A_LEAK | {"slow-watch"}
        rest = [c for c in plan if c not in clean]
        first, last = [c for c in plan if c in clean] + rest[::2], DRIVER_CONDS * a.drivers + rest[1::2]
        rng.shuffle(first)
        rng.shuffle(last)
        plan = first + last
    return plan


def cmd_blind(a):
    os.makedirs(a.out, exist_ok=True)
    if a.drivers:
        up = decoys_up()
        where(a.out, "INNOCENT LOOK-ALIKE DRIVERS LOADED THE WHOLE TIME: %s" % (", ".join(up) or "none"))
    else:
        where(a.out)
    plan = blind_plan(a)
    path = os.path.join(a.out, "blind.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["trial", "time", "planted", "bug_ids", "guilty_ids", "bystander_id", "test", "held", "kind", "how", "named_ids", "maybe", "answer", "correct", "seconds", "shared", "n"])
        for i, cond in enumerate(plan, 1):
            why = guard(a.avoid_quarter)
            if why:
                print("STOPPED before trial %d: %s" % (i, why))
                break
            t0 = time.time()
            by, by_ids = plant("bystander", "200") if i % 2 == 0 else ([], [])
            try:
                bug, ids = plant(cond)
                try:
                    j = ask_tool("doctor", "--json", "--quick")
                finally:
                    unplant(bug)
            finally:
                for x in by:
                    x.kill()
                    x.wait()
            got, named, correct = score(cond, ids, j)
            answer = ANSWER.get(got, "%s/%s" % got)
            w.writerow([i, time.strftime("%H:%M:%S"), cond, " ".join(map(str, ids)), " ".join(map(str, guilty(cond, ids))), by_ids[0] if by else 0, j["test"], j["held"], j["kind"], j["how"],
                        " ".join(map(str, named)), " ".join(str(m["pid"]) for m in j.get("maybe", [])[:8]), answer, int(correct), "%.1f" % (time.time() - t0), int(j.get("shared", False)), j["n"]])
            f.flush()
            if not correct:
                with open(os.path.join(a.out, "blind-wrong-said.txt"), "a", encoding="utf-8") as g:
                    g.write("=== trial %d, planted %s (ids %s)\n%s\n" % (i, cond, ids, LAST["said"]))
            print("%3d/%d  planted %-15s%s -> tool said %-14s %s" % (i, len(plan), cond, " +bystander" if by else "           ", answer, "ok" if correct else "WRONG  " + json.dumps(j)), flush=True)
    report_blind(a.out)


def cmd_dose(a):
    os.makedirs(a.out, exist_ok=True)
    if not os.path.exists(os.path.join(a.out, "where.txt")):
        where(a.out)
    path = os.path.join(a.out, "dose.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["share_set", "check", "held", "of", "test", "complete"])
        for share in a.shares:
            why = guard(False)
            if why:
                print("STOPPED: " + why)
                break
            if a.avoid_quarter:
                # a block keeps its leak planted for a few minutes: start it only with room before the next quarter hour
                need = a.m * 5.5 + 60
                t = time.localtime()
                left = 15 * 60 - ((t.tm_min % 15) * 60 + t.tm_sec)
                if left < need:
                    time.sleep(left + 75)
            bug, _ = plant("watch-proc", str(share))
            try:
                for i in range(a.m):
                    j = ask_tool("check", "--json")
                    complete = j["test"] != "unsure" or "some stayed and some went" in LAST["said"]
                    w.writerow([share, i + 1, j["held"], j["n"], j["test"], int(complete)])
                    f.flush()
            finally:
                unplant(bug)
            print("share %.2f done" % share, flush=True)
    report_dose(a.out)


# ----------------------------------------------------------------------------- the reports
def report_blind(out):
    rows = list(csv.DictReader(open(os.path.join(out, "blind.csv"), encoding="utf-8")))
    if not rows:
        return
    lines = []
    say = lines.append
    N = len(rows)
    right = sum(int(r["correct"]) for r in rows)
    conds = [c for c in CONDS + DRIVER_CONDS if any(r["planted"] == c for r in rows)]
    try:
        say(open(os.path.join(out, "where.txt"), encoding="utf-8").read().strip())
    except OSError:
        pass
    say("BLIND TRIALS: %d trials, %d kinds of planted condition, order shuffled, the tool told nothing." % (N, len(conds)))
    say("A trial counts as right only if the 3 second test said the right word, the tool then said the right KIND, and it named exactly the")
    say("guilty programs, by id. One innocent name = wrong. innocent-parent: nobody named, and the real holder on the list of possible ones.")
    say("")
    say("%-15s %6s %5s   %s" % ("planted", "right", "of", "what the data proves (95% confidence, exact binomial)"))
    for c in conds:
        rs = [r for r in rows if r["planted"] == c]
        k, n = sum(int(r["correct"]) for r in rs), len(rs)
        if c == "none":
            say("%-15s %6d %5d   false alarm rate is at most %.1f%%" % (c, k, n, 100 * upper_bound(n - k, n)))
        else:
            say("%-15s %6d %5d   it gets this one right at least %.1f%% of the time" % (c, k, n, 100 * lower_bound(k, n)))
    say("%-15s %6d %5d   overall it is right at least %.1f%% of the time" % ("ALL", right, N, 100 * lower_bound(right, N)))
    missed = [r for r in rows if not int(r["correct"])]
    blames = [r for r in missed if set(r["named_ids"].split()) - set(r["guilty_ids"].split())]
    silent = [r for r in missed if r["kind"] in ("unclear", "unsure") and not r["named_ids"].split()]
    say("")
    say("NOT RIGHT: %d. In %d of those it said that it cannot tell and named nobody. In %d it named somebody innocent. In %d it was wrong another way." % (
        len(missed), len(silent), len(blames), len(missed) - len(silent) - len(blames)))
    say("Somebody innocent named: %d of %d trials, so at most %.1f%% of the time (95%% confidence)." % (len(blames), N, 100 * upper_bound(len(blames), N)))
    loud = [r for r in rows if r.get("bystander_id", "0") != "0"]
    if loud:
        calm = [r for r in rows if r.get("bystander_id", "0") == "0"]
        blamed = sum(1 for r in loud if r["bystander_id"] in r["named_ids"].split())
        say("")
        say("INNOCENT BYSTANDER: in %d of the trials a busy program was opening and closing bursts of handles the whole time." % len(loud))
        say("   without it: %d of %d right | with it: %d of %d right | times the bystander was named at all: %d" % (
            sum(int(r["correct"]) for r in calm), len(calm), sum(int(r["correct"]) for r in loud), len(loud), blamed))
    say("")
    say("WHAT IT SAID, AGAINST WHAT WAS PLANTED (rows = planted, columns = the tool's answer)")
    known = [x for x in ["none", "watch-proc", "watch-thread", "own-proc", "own-thread", "own-mixed", "slow-watch", "pile, unnamed", "driver-ref", "driver-handle"]
             if any(ANSWER[EXPECT[c]] == x for c in conds) or any(r["answer"] == x for r in rows)]
    answers = known + sorted({r["answer"] for r in rows} - set(known))
    say("%-15s" % "" + "".join("%14s" % x for x in answers))
    for c in conds:
        rs = [r for r in rows if r["planted"] == c]
        say("%-15s" % c + "".join("%14d" % sum(1 for r in rs if r["answer"] == x) for x in answers))
    if "driver-d2d" in conds:
        say("(driver-ref, driver-d2d and driver-tag are all 'a driver holds a reference' to the quick doctor, so they share")
        say(" a column. Telling them apart, and finding the driver file, is the separate NAMING test.)")
    say("")
    options = len({EXPECT[c] for c in conds})
    p_luck = binom_tail_ge(right, N, 1.0 / options)
    say("COULD IT BE LUCK? A tool that guessed among the %d possible answers would be right 1 time in %d," % (options, options))
    say("and that is before it also has to name the right program out of every program running.")
    say("Chance of guessing %d or more right out of %d: %s" % (right, N, ("%.1e" % p_luck) if p_luck > 0 else "less than 1e-300"))
    healthy = [r for r in rows if r["planted"] == "none"]
    import zombie_alarm as z
    # Older files have no n. Only a healthy quick test guarantees all 30 in those files.
    sizes = [int(r["n"]) if r.get("n") else z.MANY if r["test"] == "healthy" else 0 for r in healthy]
    kids = sum(sizes)
    held = sum(int(r["held"]) for r in healthy)
    if 0 in sizes or any(r["test"] == "unsure" for r in healthy):
        say("FALSE ALARMS. Incomplete counts. No per-program bound.")
    elif kids:
        q = upper_bound(held, kids)
        say("")
        say("FALSE ALARMS. With nothing planted, %d test programs were started and %d stayed held after 3 seconds." % (kids, held))
        say("Assuming independent starts, the upper bound per program is %.3f%% (95%% confidence)." % (100 * q))
        say("These tests do not measure how often an alarm box opens.")
    secs = [float(r["seconds"]) for r in rows]
    say("")
    say("Trial time: middle %.1f s, longest %.1f s." % (sorted(secs)[len(secs) // 2], max(secs)))
    text = "\n".join(lines)
    open(os.path.join(out, "blind-report.txt"), "w", encoding="utf-8").write(text + "\n")
    print("\n" + text)


def report_dose(out):
    rows = list(csv.DictReader(open(os.path.join(out, "dose.csv"), encoding="utf-8")))
    if not rows:
        return
    lines = []
    say = lines.append
    rng = random.Random(7)
    say("DOSE TEST: a planted leak grabs only a share of new programs; `check`, the 3 second test with 6 programs, runs many times.")
    say("If each program is grabbed independently with chance p, the number held out of 6 is Binomial(6, p), so:")
    say("   LEAKING (6 of 6) happens p^6 of the time, healthy (0 of 6) happens (1-p)^6, and the rest is 'unsure'.")
    say("")
    for share in sorted({r["share_set"] for r in rows}, key=float):
        rs = [r for r in rows if r["share_set"] == share]
        m = len(rs)
        hs = [int(r["held"]) for r in rs]
        if any(r.get("complete") == "0" or r["of"] != "6" or not 0 <= h <= 6 or
               r["test"] != ("healthy" if not h else "LEAKING" if h == 6 else "unsure") for r, h in zip(rs, hs)):
            say("share set to %s: incomplete or inconsistent counts. No fit." % share)
            continue
        p = sum(hs) / (6.0 * m)
        obs = [hs.count(i) for i in range(7)]
        exp = [m * binom_pmf(i, 6, p) for i in range(7)]

        def stat(o, e):
            return sum((oi - ei) ** 2 / ei for oi, ei in zip(o, e) if ei > 1e-12)
        s0 = stat(obs, exp)
        # How often would pure binomial luck look at least this far from the prediction? Simulated 20,000 times.
        worse = 0
        for _ in range(20000):
            sim = [sum(1 for _ in range(6) if rng.random() < p) for _ in range(m)]
            ps = sum(sim) / (6.0 * m)
            if stat([sim.count(i) for i in range(7)], [m * binom_pmf(i, 6, ps) for i in range(7)]) >= s0:
                worse += 1
        fit = worse / 20000.0
        say("share set to %s: %d tests, measured p = %.3f" % (share, m, p))
        say("   held out of 6:   " + "  ".join("%d:%d" % (i, obs[i]) for i in range(7)))
        say("   binomial says:   " + "  ".join("%d:%.1f" % (i, exp[i]) for i in range(7)))
        say("   LEAKING seen %d, predicted %.1f | healthy seen %d, predicted %.1f | unsure seen %d, predicted %.1f" % (
            obs[6], exp[6], obs[0], exp[0], m - obs[6] - obs[0], m - exp[6] - exp[0]))
        say("   fit: pure chance would look this far off or further %.0f%% of the time (%s)" % (
            100 * fit, "matches the model" if fit >= 0.05 else "DOES NOT match the model"))
        say("")
    text = "\n".join(lines)
    open(os.path.join(out, "dose-report.txt"), "w", encoding="utf-8").write(text + "\n")
    print("\n" + text)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["blind", "dose", "name", "stats"])
    ap.add_argument("dir", nargs="?")
    ap.add_argument("--n", type=int, default=60, help="blind: trials per condition")
    ap.add_argument("--m", type=int, default=40, help="dose: tests per share. name: runs per driver")
    ap.add_argument("--drivers", type=int, default=0, metavar="N", help="blind: also plant each test driver N times (TEST VM ONLY)")
    ap.add_argument("--shares", type=float, nargs="+", default=[0.3, 0.5, 0.7, 0.9])
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default=os.path.join(HERE, "results"))
    ap.add_argument("--avoid-quarter", action="store_true", help="pause around every quarter hour")
    a = ap.parse_args()
    if a.mode == "blind":
        cmd_blind(a)
    elif a.mode == "dose":
        cmd_dose(a)
    elif a.mode == "name":
        cmd_name(a)
    else:
        for name, fn in (("blind.csv", report_blind), ("dose.csv", report_dose), ("naming.csv", report_name)):
            if os.path.exists(os.path.join(a.dir, name)):
                fn(a.dir)
