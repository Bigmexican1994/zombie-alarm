"""The corner cases that once fooled this tool, each on a made up PC:  python tests/cases.py

Every one of these is a mistake an earlier version really made. A second AI model was asked to break the tool, and
it found them. simulate.py asks "how often can luck fool it". This asks "do the old mistakes stay fixed".
Takes a few seconds. Starts nothing, needs no admin. Exits with 1 when one of them is back."""
import contextlib, io, os, random, sys, tempfile
import simulate as s
z, F, failed = s.z, s.FOREVER, []
real = {n: getattr(z, n) for n in ("_spawn", "_held", "claims_by_owner", "live", "kept_threads", "time", "thread_objects", "live_threads", "leak_test", "diagnose", "dead_pile", "piles", "_box")}


def check(name, good, said):
    print("%s  %s" % ("ok  " if good else "FAIL", name) + ("" if good else "\n        it said: %s" % (said,)), flush=True)
    failed.extend([] if good else [name])


def ask(pc, first=6):
    """The closer look, on this made up PC. Returns (kind, who was named: guilty numbers, or INNOCENT, shared)."""
    pc.plug()
    kids = pc.spawn(first)
    pc.sleep(3)
    r = z.diagnose(earlier=kids)
    return r["kind"], tuple(sorted((pc.guilty.index(p) if p in pc.guilty else "INNOCENT" for _, p, _ in r["holders"]), key=str)), r["shared"]


class KeepsTheFirst12(s.FakePC):
    """Keeps the programs of the first test for good, and lets every later one go after 8 seconds."""
    def spawn(self, n, keep=None):
        batch = super().spawn(n)
        for pid, _, _ in batch:
            self.held[pid] = [(0, F if len(self.held) <= 12 else self.now + 8)]
        return batch


class Drift(s.FakePC):
    """Two programs share the leak and each closes 3 handles of its own per batch. An innocent one opens 6."""
    def __init__(self, rng):
        super().__init__(rng, [("1 of 2", F, 0), ("2 of 2", F, 0)])
        self.others, self.wild, self.busy, self.own = {4: 3000, 200: 50}, {4: 0, 200: 0}, {101: 0, 102: 0}, {101: 900, 102: 900}

    def spawn(self, n, keep=None):
        if self.held:
            self.own[101] -= 3
            self.own[102] -= 3
            self.others[200] += 6
        return super().spawn(n)


class Flock(s.FakePC):
    """An innocent program starts 20 programs of its own every 20 seconds and keeps every one. Nothing else goes on."""
    def __init__(self, rng, holders, offset):
        super().__init__(rng, holders)
        self.rush, self.hoards, self.burst, self.strange, self.shut, self.kept = 0, 0, F, [], 0, {200: 0, 206: 0}
        self.wild, self.flock, self.takes_off = {p: 0 for p in self.wild}, (20, 20.0), self.now + offset


def reads(words, held):
    """Makes the 3 second test say these words, one after the other. held: how many of the test programs are still there each time."""
    words, held, started = list(words), list(held), []

    def test(n=6, wait=3.0, keep=None):
        started.append(n)
        return words.pop(0), [(1, 2)] * held.pop(0), [(1, 1)] * n, ""
    z.leak_test = test
    return started


def pile(n, parent, claims, running, strays=0):
    """n dead programs, all started by `parent`, and who has how many claims. Returns (hoarders named, exit code, text)."""
    z.live = lambda born=False: {p: (1 if born else "p%d.exe" % p) for p in running}
    looks = []                                          # claims: {id: how many}, or a function that says it for each look
    z.claims_by_owner = lambda: (looks.append(1), (claims(len(looks)) if callable(claims) else claims, {}, {}))[1]
    z.time = type("Clock", (), {"time": staticmethod(lambda: 1e9), "sleep": staticmethod(lambda s: None)})
    dead, out = [{"pid": 9000 + 4 * i, "parent": parent, "held_by": "program", "born": 5} for i in range(n)], io.StringIO()
    dead += [{"pid": 100 + 4 * i, "parent": 1, "held_by": "thread", "born": 5} for i in range(strays)]
    hs, others, maybe = z.piles(dead)
    with contextlib.redirect_stdout(out):
        code = z.say_pile(dead, hs, others, maybe)
    return [h["pid"] for h in hs], code, out.getvalue()


def alarm(reads, still, pile=(), piles=((), 0), some=0):
    """The scheduled alarm. reads: what the 3 second test says, time after time. still: is any of the first six still held?
    pile: the old dead programs on the books. piles: who keeps them, on the second look. some: how many of six an "unsure" test still sees. Returns (exit code, did it open a box, what it wrote in the log)."""
    kids, boxes, log, looked, reads, again = [(1, 1)] * 6, [], [], [], list(reads), []
    z.leak_test = lambda n=6, wait=3.0, keep=None: (reads[0], [(1, 2)] * {"LEAKING": 6, "unsure": some, "healthy": 0}[reads.pop(0)], list(kids), "")
    z._held = lambda k: ([(1, 2)] if still else [], 0)
    z.diagnose = lambda earlier=(): looked.append(1) or {"kind": "unclear", "how": "process", "holders": [], "shared": False, "few": True, "why": "6 stayed"}
    z.dead_pile = lambda: (list(pile), [], {}, 0)
    z.piles = lambda dead, floor=100: ([], len(dead) if piles[0] else 0, []) if again.append(1) or len(again) == 1 else (list(piles[0]), piles[1], [])
    z._box = lambda title, text, seconds=0: boxes.append(text)
    z.time = type("Clock", (), {"time": staticmethod(lambda: 1e9), "sleep": staticmethod(lambda s: None), "strftime": staticmethod(lambda *a: "")})
    with tempfile.TemporaryDirectory() as home:
        code = z._alarm_look(type("Args", (), {"quiet_hours": 12}), home, log.append)
    return code, bool(boxes), log


def main():
    many = [random.Random(i) for i in range(40)]
    pcs = [s.FakePC(random.Random(i), [(1.0, F, 0), (1.0, 14, 0)]) for i in range(150)]
    got = [(pc.calm, ask(pc)[1]) for pc in pcs]
    check("one keeps them all, another lets go after 14 seconds: only the first is named, always on a calm PC", {a for calm, a in got if calm} == {(0,)} and {a for _, a in got} <= {(), (0,)}, got)
    got = {ask(s.FakePC(r, [(1.0, F, 0)], "hidden threads")) for r in many}
    check("a program holds threads that Windows will not show: no driver is blamed", got == {("unclear", (), False)}, got)
    got = {ask(s.FakePC(r, [(1.0, 8, 0.4)], "hidden threads")) for r in many}
    check("the same, and 6 in 10 are let go after 8 seconds: no driver is blamed", got == {("unclear", (), False)}, got)
    got = {ask(s.FakePC(r, [], "nothing"))[0] for r in many}
    check("a real driver leak is still blamed on a driver", got == {"driver"}, got)
    got = {ask(KeepsTheFirst12(r, [(1.0, 8, 0)]), 12)[0] for r in many}
    check("the first 12 are kept for good, the later ones are not: that is never called slow or healthy", got == {"unclear"}, got)
    got = [ask(s.FakePC(random.Random(i), [(0.25, F, 0), (1.0, 8, 0), (1.0, 14, 0)])) for i in range(150)]
    check("1 in 4 is kept, next to two slow ones: only the real one is ever named", {a[1] for a in got} <= {(), (0,)}, got)
    pcs = [s.FakePC(random.Random(i), [(1.0, 10, 0), (0.4, F, 0)]) for i in range(200)]
    got = [(pc.calm, ask(pc)[1]) for pc in pcs]
    calm = [a for is_calm, a in got if is_calm]
    check("4 in 10 are kept, next to a slow one: the real one is named nearly every time on a calm PC, and somebody innocent at most once in 200", sum(a not in ((), (1,)) for _, a in got) <= 1 and calm.count((1,)) >= 0.93 * len(calm), got)
    busy = [s.FakePC(random.Random(i), [("1 of 2", F, 0), ("2 of 2", F, 0)]) for i in range(150)]
    got = [ask(pc)[1] for pc in busy if pc.rush >= 1]
    check("two share a leak while many other programs start and end: never only one of the two", {(0,), (1,)}.isdisjoint(got), got)
    pcs = [s.FakePC(r, [(1.0, 14, 0), (0.1, F, 0)]) for r in many]
    said = [ask(pc) for pc in pcs]
    got = {a for a, pc in zip(said, pcs) if any(t == F for u in pc.held.values() for _, t in u)}      # by luck it can keep none at all
    check("only 1 in 10 is kept, next to a slow one: a leak, and no innocent is named", got <= {("unclear", (), False), ("program", (1,), False)} and ("unclear", (), False) in got, got)
    got = {ask(s.FakePC(r, [(1.0, 14, 0.1)])) for r in many}
    check("one keeps 1 in 10 and lets the rest go: a leak, no driver is blamed", got <= {("unclear", (), False), ("program", (0,), False)} and ("unclear", (), False) in got, got)
    got = {ask(s.FakePC(r, [(1.0, 8, 0.03)]))[0] for r in many}
    check("one or two of all are kept for good: that is not called harmless", got <= {"unclear", "slow"} and "unclear" in got, got)
    got = ask(Drift(random.Random(1)))
    check("an innocent program that opens six handles every time is not blamed with two real ones", "INNOCENT" not in got[1], got)
    got = [ask(Flock(random.Random(i), [(1.0, F, 0)], i / 5.0)) for i in range(100)]
    check("an innocent program that keeps 20 of its own every 20 seconds is never named with the real one", {a[1] for a in got} <= {(), (0,)} and sum(a[1] == (0,) for a in got) >= 90, got)
    got = [ask(Flock(random.Random(i), [("1 of 2", F, 0), ("2 of 2", F, 0)], i / 5.0)) for i in range(100)]
    check("nor with two that share the leak", {a[1] for a in got} <= {(), (0, 1)} and sum(a[1] == (0, 1) for a in got) >= 95, got)
    got = [ask(s.FakePC(r, [(1.0, F, 0), (1.0, F, 0)], "one each"))[1] for r in many]
    check("one holds the programs and another one their threads: both or nobody, never only one", set(got) <= {(), (0, 1)} and (0, 1) in got, got)

    def no_list():
        raise OSError("Windows does not show the list of handles")
    got = []
    for r in many:
        pc = s.FakePC(r, [(1.0, 8, 0.4)], "hidden threads")
        pc.plug()
        z.claims_by_owner, kids = no_list, pc.spawn(6)
        pc.sleep(3)
        res = z.diagnose(earlier=kids)
        got.append((res["kind"], res["started"] >= 40))
    check("no list of handles either: it takes more than ten programs before it says anything about a driver", set(got) == {("unclear", True)}, got)

    class Mixed(s.FakePC):
        """A slow one holds every program for 14 seconds. Another one keeps the thread of every third for good, and Windows does not show those."""
        def __init__(self, seed):
            super().__init__(random.Random(seed), [(1.0, 14, 0), ("1 of 3", F, 0)], "one each")

        def threads(self, pids, rest=None):
            if rest is not None:
                rest += [(born, n, 0, up) for born, n, _, up in self.rest()]
            return {}

        def all_threads(self):
            return 9000 + int(self.stray) + sum(1 in self.on(p) for p in self.held) + sum(x[1] <= self.now and any(i == 1 and t > self.now for i, t in x[2]) for x in self.strange)
    got = []
    for blind in (0, 1):
        for i in range(60):
            pc = Mixed(i)
            pc.plug()
            z.claims_by_owner = no_list if blind else z.claims_by_owner
            kids = pc.spawn(6)
            pc.sleep(3)
            got.append(z.diagnose(earlier=kids)["kind"])
    check("a slow one lets go, and a third is kept by threads that Windows does not show: a driver is blamed at most 1 time in 20", got.count("driver") <= 6, got)
    pcs = [s.FakePC(random.Random(i), [(0.25, F, 0)]) for i in range(300)]
    got = []
    for pc in pcs:
        pc.plug()
        got.append(z.diagnose()["kind"])
    check("1 in 4 is kept, and the first ten all got away: `who` goes on until 40 did", got.count("none") <= 1, got)
    for n, f in real.items():
        setattr(z, n, f)
    said = io.StringIO()
    started = reads(["healthy", "unsure"], [0, 5])
    with contextlib.redirect_stdout(said):
        got = z.sure_test(6, 3.0)
    check("the doctor: six got away and five of the next 24 did not. That is not healthy", got[0] == "unsure" and len(got[1]) == 5 and started == [6, 24], (got, started))
    for n, f in real.items():
        setattr(z, n, f)
    got = pile(1000, 50, {50: 1003, 4: 2200}, [4, 50, 60])
    check("a parent that holds its own 1,000 children is named, as the most likely one", got[0] == [50] and "most likely" in got[2], got)
    got = pile(1000, 50, {50: 950, 60: 1000, 4: 10}, [4, 50, 60])
    check("a parent with 950 other handles is not blamed for 1,000 children held elsewhere", got[0] == [] and got[1] == 1 and "p60.exe" in got[2], got)
    got = pile(1000, 50, {50: 1000, 60: 1000, 4: 10}, [4, 50, 60])
    check("two programs that fit equally well: both are listed, nobody is blamed", got[0] == [] and "p50.exe" in got[2] and "p60.exe" in got[2], got)
    many_run = [4] + list(range(50, 450))
    got = pile(236, 77, {50: 205, 60: 826, 61: 30, 4: 2214}, many_run)
    check("one holds 200, and 36 more belong to others, as on any PC: it is on the list, and comes first", got[0] == [] and "first:\n      p50.exe" in got[2] and "p61.exe" not in got[2], got)
    got = pile(100, 50, {50: 94, 60: 100}, many_run)
    check("a parent with 94 claims is not blamed for 100 children", got[0] == [] and "p60.exe" in got[2], got)
    got = pile(100, 50, {50: 97, 60: 100}, many_run)
    check("nor is one with 97", got[0] == [] and "p60.exe" in got[2], got)
    got = pile(100, 50, {50: 100, 60: 130, **{70 + i: 101 + i for i in range(9)}}, many_run)
    check("nine others fit as well: every one is shown, and it only says maybe", "p60.exe" in got[2] and "maybe" in got[2] and "most likely" not in got[2], got)
    got = pile(100, 50, {50: 100, 60: 100}, many_run)
    check("a parent that fits, next to another one that fits: the other one is shown, too", got[0] == [50] and "p60.exe" in got[2], got)
    got = pile(200, 50, lambda look: {50: 203, 60: 900 if look % 5 else 12}, [4, 50, 60])
    check("a busy program that opens and closes hundreds is no rival for a parent that really keeps 200", got[0] == [50] and "most likely" in got[2], got)
    got = pile(300, 77, {50: 301, 4: 2000}, [4, 50, 60], strays=3)
    check("three strays that are held another way do not push the real holder off the list", not got[0] and "p50.exe [50]" in got[2] and "p60" not in got[2], got)
    got = pile(200, 77, {50: 100, 60: 100, 4: 200}, [4, 50, 60])
    check("Windows' own System process has enough handles by luck: that is no proof, and not a clean bill", got[1] == 1 and "proves nothing" in got[2], got)
    got = alarm(["LEAKING", "healthy"], True)
    check("the alarm: the second six are let go, the first six are not. It does not call that healthy", got[:2] == (1, True), got)
    got = alarm(["unsure", "healthy"], True, some=2)
    check("the alarm: two of the first six are still there. It looks closer, and says so", got[:2] == (1, True), got)
    got = alarm(["unsure", "healthy"], False, some=2)
    check("the alarm: they were only slow to go. It stays quiet", got[1] is False, got)
    old = [{"pid": 9000 + 4 * i, "parent": 50, "held_by": "program", "born": 5} for i in range(1200)]
    got = alarm(["healthy"], False, old, ([{"pid": 50, "name": "p50.exe", "count": 1200, "how": "process", "rivals": []}], 0))
    check("the alarm: only the second look shows whose pile it is. It says so", got[:2] == (1, True) and "p50.exe" in "".join(got[2]), got)
    got = alarm(["healthy"], False, old, ([{"pid": 50, "name": "p50.exe", "count": 1200, "how": "process", "rivals": ["p60.exe [60]"]}], 0))
    check("the alarm: another program could be keeping them just as well. It says maybe, and tells which", "maybe" in "".join(got[2]) and "p60.exe" in "".join(got[2]) and "most likely" not in "".join(got[2]), got)
    loose = [{"pid": 9000 + 4 * i, "parent": 1, "held_by": "loose", "born": 5} for i in range(1200)]
    got = alarm(["healthy"], False, loose)
    check("the alarm: 1,200 are kept and none of them has a handle. It says so", got[:2] == (1, True), got)
    got = alarm(["healthy"], False, loose[:20])
    check("the alarm: 20 of those are normal, so it stays quiet", got[:2] == (0, False), got)
    print("%s" % ("ALL OK" if not failed else "%d ARE BACK" % len(failed)))
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
