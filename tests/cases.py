"""The corner cases that once fooled this tool, each on a made up PC:  python tests/cases.py

Every one of these is a mistake an earlier version really made. A second AI model was asked to break the tool, and
it found them. simulate.py asks "how often can luck fool it". This asks "do the old mistakes stay fixed".
Takes a few seconds. Starts nothing, needs no admin. Exits with 1 when one of them is back."""
import collections, contextlib, io, json, os, random, sys, tempfile
from unittest.mock import patch
import simulate as s
z, F, failed = s.z, s.FOREVER, []
real = {n: getattr(z, n) for n in ("_spawn", "_held", "claims_by_owner", "parent_handles", "parents", "live", "kept_threads", "time", "thread_objects", "live_threads", "leak_test", "diagnose", "dead_pile", "piles", "_box", "fingerprint", "scan_modules", "devices_for")}


def check(name, good, said):
    print("%s  %s" % ("ok  " if good else "FAIL", name) + ("" if good else "\n        it said: %s" % (said,)), flush=True)
    failed.extend([] if good else [name])


def ask(pc, first=6):
    """The closer look, on this made up PC. Returns (kind, who was named: guilty numbers, or INNOCENT, shared)."""
    pc.plug()
    parent_start = z.parent_handles()
    kids = pc.spawn(first)
    pc.sleep(3)
    r = z.diagnose(earlier=kids, parent_start=parent_start)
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
    """An innocent program starts 20 programs of its own every 20 seconds and keeps every one, with so many handles on each. Nothing else goes on."""
    def __init__(self, rng, holders, offset, grip=1):
        super().__init__(rng, holders)
        self.grip = {200: 1, 206: grip}
        self.rush, self.hoards, self.burst, self.strange, self.shut, self.kept = 0, 0, F, [], 0, {200: 0, 206: 0}
        self.wild, self.flock, self.takes_off = {p: 0 for p in self.wild}, (20, 20.0), self.now + offset


class Uneven(Flock):
    """The same, but it keeps one handle on one of them and two on the next, 40 of them every 40 seconds."""
    def __init__(self, rng, holders, offset):
        super().__init__(rng, holders, offset)
        self.uneven, self.flock = 2, (40, 40.0)


class Newest(s.FakePC):
    """One program keeps the newest 1,200 dead threads, and Windows shows none of them. The older programs had more than one thread each."""
    def __init__(self, rng, each):
        super().__init__(rng, [(1.0, F, 0)], "hidden threads")
        self.rush, self.burst, self.flock, self.takes_off, self.each = 0, F, (0, F), F, each

    def rest(self):
        return [(5 + k, 0, 0, 1) for k in range(max(0, 1200 - len(self.held)) // self.each)] + super().rest()

    def all_threads(self):
        return 9000 + int(self.stray) + max(1200, len(self.held))


class Swap(s.FakePC):
    """One program keeps the threads of everything that starts, and Windows shows none of that. During the test it lets go of 40 older ones."""
    each = 1                                            # how many threads the older ones had

    def __init__(self, rng, after, old=40):
        super().__init__(rng, [(1.0, F, 0)], "hidden threads")
        self.rush, self.burst, self.flock, self.takes_off, self.old, self.when = 0, F, (0, F), F, old, self.now + after

    def left(self):
        return self.old if self.now < self.when else 0

    def all_threads(self):
        return super().all_threads() + self.each * self.left()


class Ring(Swap):
    """The same, but it keeps the newest 300 all the time: for each new one it lets go of an old one. So the total stands still."""
    def left(self):
        return max(0, 300 - len(self.held))

    def rest(self):
        return [(5 + k, 0, 0, 1) for k in range(self.left())] + super().rest()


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


def alarm(reads, still, pile=(), piles=((), 0), some=0, off=0, says=None):
    """The scheduled alarm. reads: what the 3 second test says, time after time. still: is any of the first six still held?
    pile: the old dead programs on the books. piles: who keeps them, on the second look. some: how many of six an "unsure" test still sees. off: how many more dead programs are off limits. says: what the closer look finds. Returns (exit code, did it open a box, what it wrote in the log, the boxes)."""
    kids, boxes, log, looked, reads, again = [(1, 1)] * 6, [], [], [], list(reads), []
    z.leak_test = lambda n=6, wait=3.0, keep=None: (reads[0], [(1, 2)] * {"LEAKING": 6, "unsure": some, "healthy": 0}[reads.pop(0)], list(kids), "")
    z._held = lambda k: ([(1, 2)] if still else [], 0)
    z.diagnose = lambda earlier=(), parent_start=-1: looked.append(1) or says or {"kind": "unclear", "how": "process", "holders": [], "shared": False, "few": True, "why": "6 stayed"}
    z.dead_pile = lambda: (list(pile), list(range(off)), {}, 0)
    z.piles = lambda dead, floor=100: ([], len(dead) if piles[0] else 0, []) if again.append(1) or len(again) == 1 else (list(piles[0]), piles[1], [])
    z._box = lambda title, text, seconds=0: boxes.append(text)
    z.time = type("Clock", (), {"time": staticmethod(lambda: 1e9), "sleep": staticmethod(lambda s: None), "strftime": staticmethod(lambda *a: "")})
    with tempfile.TemporaryDirectory() as home:
        code = z._alarm_look(type("Args", (), {"quiet_hours": 12}), home, log.append)
    return code, bool(boxes), log, boxes


def main():
    many = [random.Random(i) for i in range(40)]
    pcs = [s.FakePC(random.Random(i), [(1.0, F, 0), (1.0, 14, 0)]) for i in range(150)]
    got = [(pc.calm, ask(pc)[1]) for pc in pcs]
    check("one keeps them all, another lets go after 14 seconds: only the first is named, always on a calm PC", {a for calm, a in got if calm} == {(0,)} and {a for _, a in got} <= {(), (0,)}, got)
    got = {ask(s.FakePC(r, [(1.0, F, 0)], "hidden threads")) for r in many}
    check("a program holds threads that Windows will not show: no driver is blamed", got == {("unclear", (), False)}, got)
    got = {ask(s.FakePC(r, [(1.0, 8, 0.4)], "hidden threads")) for r in many}
    check("the same, and 6 in 10 are let go after 8 seconds: no driver is blamed", got == {("unclear", (), False)}, got)
    got = [ask(s.FakePC(r, [], "nothing"))[0] for r in many]
    check("a real driver leak is still blamed on a driver, at least 38 times in 40, and never on a program", got.count("driver") >= 38 and set(got) <= {"driver", "unclear"}, got)
    got = [ask(Uneven(random.Random(i), hold, i / 2.5)) for i in range(100) for hold in ([(1.0, F, 0)], [("1 of 2", F, 0), ("2 of 2", F, 0)])]
    check("nor when it keeps one on this and two on the next: at most 1 in 200, and the real ones are named half the time", sum(bool(set(a[1]) - {0, 1}) for a in got) <= 1 and sum(a[1] in ((0,), (0, 1)) for a in got) >= 100, got)
    got = collections.Counter(ask(Newest(random.Random(i), (1, 5, 20)[i % 3]))[0] for i in range(60))
    check("a program keeps the newest 1,200 threads, hidden, and the older ones came five or twenty from one program: no driver is blamed", set(got) == {"unclear"}, got)
    pc = s.FakePC(random.Random(1), [(1.0, F, 0), (1.0, F, 0)])
    pc.rush, pc.burst, pc.flock, pc.takes_off = 0, F, (0, F), F
    pc.plug()
    r, said = z.diagnose(earlier=pc.spawn(6)), io.StringIO()
    with contextlib.redirect_stdout(said):
        z.say_diagnosis(r)
    check("two programs hold every one of them: both are named, and it says that both have to let go", r["shared"] and len(r["holders"]) == 2 and "MORE THAN ONE" in said.getvalue() and "the last of them closes" in said.getvalue(), said.getvalue())
    check("it counts all the ones that were held, the extra batch too", r["held"] == r["left"] == r["started"], r)
    pc = s.FakePC(random.Random(2), [(1.0, 8, 0)])
    pc.plug()
    first, still = pc.spawn(6), z._held
    z._held = lambda kids: (still(kids)[0], 1 if kids[:1] == first[:1] and len(kids) == 6 else 0)
    r = z.diagnose(earlier=first)
    check("Windows will not say what became of one of the first six: that is not healthy", r["kind"] == "unsure", r)
    real_diagnose, z.diagnose = z.diagnose, lambda earlier=(), parent_start=-1: {"kind": "none", "holders": [], "shared": False}
    got = [s.one(random.Random(3), *how)[0] for how in (([(1.0, F, 0)], [], "hidden threads"), ([], [], "programs"), ([], ["driver"], "nothing"), ([], ["driver"], "bare threads"))]
    z.diagnose = real_diagnose
    check("simulate.py does not call an all clear right when somebody keeps hidden threads, when nobody can see the holder, or when it is a driver", got == ["WRONG"] * 4, got)

    def shy(pids, rest=None):
        raise OSError("Windows would not say")
    got = []
    for seed in range(6):
        pc = s.FakePC(random.Random(seed), [(1.0, F, 0)], "threads")
        pc.plug()
        z.kept_threads, first = shy, pc.spawn(6)
        pc.sleep(3)
        try:
            got.append(z.diagnose(earlier=first)["kind"])
        except OSError:
            got.append("crashed")
    check("Windows will not say how many claims there are on the threads: that is no reason to blame a driver", got == ["unclear"] * 6, got)
    got = []
    for seed in (2, 14, 173):
        pc = s.FakePC(random.Random("quarter %d" % seed), [(1.0, 14, 0.27)])
        pc.plug()
        first = pc.spawn(6)
        pc.sleep(3)
        r = z.diagnose(earlier=first)
        got.append(bool(r["holders"]) and r["left"] < z.ENOUGH * r["started"])
    check("fewer than a quarter stayed: nobody is named, after the extra batch of 80 neither", not any(got), got.count(True))

    class OnlyNew(s.FakePC):
        """The holder keeps every fourth program, and never more than the newest `most` of them."""
        most = 32

        def spawn(self, n, keep=None):
            batch = super().spawn(n, keep)
            mine = [p for p in self.held if self.on(p)]
            for p in mine[:-self.most]:
                self.held[p] = []
            return batch
    got = []
    for seed in range(12):
        pc = OnlyNew(random.Random("cap %d" % seed), [("1 of 4", F, 0)])
        pc.calm = True
        pc.plug()
        first = pc.spawn(6)
        pc.sleep(3)
        r = z.diagnose(earlier=first)
        there = sum(1 for k in r["kids"] if pc.on(k[0]))
        got.append((there, r["left"], bool(r["holders"]) and there < z.ENOUGH * r["started"]))
    check("somebody keeps only the newest 32: what is left is counted, not added up", all(a == b and not c for a, b, c in got), got)
    got = []
    for seed in (7, 17, 21, 45):
        pc = s.FakePC(random.Random("slow 0.1 %d" % seed), [(0.1, 8, 0)])
        pc.plug()
        first = pc.spawn(6)
        pc.sleep(3)
        r = z.diagnose(earlier=first)
        got.append((r["kind"], [p for _, p, _ in r["holders"] if p != 101]))
    check("a slow one that grabs 1 in 10 and lets all of them go: nobody innocent is named for it", not any(names for _, names in got), got)
    two = {"kind": "program", "holders": [(30, 101, "a"), (30, 102, "b")], "shared": False}
    real_diagnose, z.diagnose, got = z.diagnose, lambda earlier=(), parent_start=-1: two, []
    for two["shared"] in (False, True):
        got.append(s.one(random.Random(3), [("1 of 2", F, 0), ("2 of 2", F, 0)], [0, 1])[0])
    z.diagnose = real_diagnose
    check("simulate.py: two are guilty, and it says that one of them is. That is a list, not a full hit", got == ["a list", "right"], got)
    got = [ask(s.FakePC(r, [], "bare threads")) for r in many]
    check("a driver keeps their threads, with no handle on any of them: it is found, and no program is blamed", sum(a[0] == "driver" for a in got) >= 38 and not any(a[1] for a in got), got)
    got = {ask(KeepsTheFirst12(r, [(1.0, 8, 0)]), 12)[0] for r in many}
    check("the first 12 are kept for good, the later ones are not: that is never called slow or healthy", got == {"unclear"}, got)
    got = [ask(s.FakePC(random.Random(i), [(0.25, F, 0), (1.0, 8, 0), (1.0, 14, 0)])) for i in range(150)]
    check("1 in 4 is kept, next to two slow ones: only the real one is ever named (luck gets 1 in 150 at most)", sum(a[1] not in ((), (0,)) for a in got) <= 1, got)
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
    class Watcher(s.FakePC):
        """One extra handle on the running parent for every test program started."""
        def parent_handles(self):
            return len(self.held)

        def claims(self):
            p, t, b = super().claims()
            p[207] += self.parent_handles()
            b[207] += self.parent_handles()
            return p, t, b

    class Glance(s.FakePC):
        """The same, but it lets go of the parent after five seconds. That must not cost the holder its name."""
        def __init__(self, *a):
            super().__init__(*a)
            self.seen = []

        def spawn(self, n, keep=None, **k):
            batch = super().spawn(n, keep, **k)
            self.seen += [self.now - self.pace * (n - 1 - i) for i in range(n)]
            return batch

        def parent_handles(self):
            return 6 + sum(t + 5 > self.now for t in self.seen)

        def claims(self):
            p, t, b = super().claims()
            p[207] += self.parent_handles()
            b[207] += self.parent_handles()
            return p, t, b

    got = [ask(Glance(random.Random(i), [(1.0, F, 0)]))[1] for i in range(40)]
    check("a monitor that lets go of the parent after five seconds does not hide the holder", set(got) <= {(), (0,)} and sum(a == (0,) for a in got) >= 24, got)
    split = [("%d of 3" % i, F, 0) for i in (1, 2, 3)]
    got = {ask(Watcher(random.Random(i), split)) for i in range(10)}
    check("a monitor holds the parent while three others share the leak: no name", got == {("unclear", (), False)}, got)
    class Busy(Watcher):
        """And one on every other new program, too, for good. So it gains far more than this script alone can explain."""
        def claims(self):
            p, t, b = super().claims()
            more = sum(x[0] <= self.now for x in self.strange)
            p[207] += more
            b[207] += more
            return p, t, b

    got = {ask(Busy(random.Random(i), []))[1] for i in range(150)}
    check("a monitor that watches everything on a busy PC is not taken for a holder that nobody can see", got == {()}, got)
    got = [ask(Watcher(random.Random(i), [(1.0, F, 0)], "threads"))[1] for i in range(10)]
    check("watching the parent does not hide a thread holder", (0,) in got and set(got) <= {(), (0,)}, got)
    def quiet(pc):
        pc.rush, pc.burst, pc.takes_off, pc.strange = 0, F, F, []
        pc.wild, pc.busy = {p: 0 for p in pc.wild}, {p: 0 for p in pc.busy}
        pc.pace, pc.look, pc.began = 0.04, 0.2, pc.now
        return pc

    class TwoMonitors(Glance):
        """One keeps every handle on the parent. The other lets go after five seconds."""
        def parent_handles(self):
            return super().parent_handles() + len(self.held)

        def claims(self):
            p, t, b = super().claims()
            short = super().parent_handles()
            for row in (p, b):
                row[207] -= short
                row[208] += short
            return p, t, b

    class Flush(Watcher):
        """The monitor clears its list just as Windows finishes counting its handles."""
        cleared = False

        def spawn(self, n, keep=None):
            batch = super().spawn(n, keep)
            self.until = self.now + z.SETTLE
            return batch

        def parent_handles(self):
            return 0 if self.cleared else len(self.held)

        def claims(self):
            tables = super().claims()
            self.cleared = self.now >= self.until
            return tables

    class Own(Watcher):
        """An unseen holder has a quarter. A monitor watches that many parents and keeps its own children, too."""
        def parent_handles(self):
            return len(self.held) // 4

        def rest(self):
            return [(i / 2, 1, 0, 207) for i in range(int(2 * self.began), int(2 * self.now))]

        def claims(self):
            p, t, b = super().claims()
            for row in (p, b):
                row[101] -= self.parent_handles()        # the unseen holder has these instead
                row[207] += len(self.rest())
            return p, t, b

    class Boundary(s.FakePC):
        """Three of a bystander's children pass the cutoff during the last count."""
        born = None

        def spawn(self, n, keep=None):
            batch = super().spawn(n, keep)
            if n == 20:
                self.born = self.now - 0.4
            return batch

        def rest(self):
            return [] if self.born is None else [(self.born, 1, 0, 207)] * 3

        def claims(self):
            p, t, b = super().claims()
            for row in (p, b):
                row[207] += len(self.rest())
            return p, t, b

        def all_threads(self):
            if self.born and self.now - self.born >= z.SETTLE:
                self.sleep(0.4)
            return super().all_threads()

    class Falling(s.FakePC):
        """One program drops 45 handles on the script. A monitor takes one per child, now or on the retry."""
        retry = dim = False

        def parts(self):
            n = len(self.held)
            start = 6 + sum(z.BATCHES) if self.retry else 0
            return max(0, n - start), 45 if n <= 6 or start and start <= n < start + 60 else 0

        def parent_handles(self):
            if self.dim and len(self.held) == 16:
                self.dim = False
                return None
            return sum(self.parts())

        def claims(self):
            p, t, b = super().claims()
            for row in (p, b):
                for pid, n in zip((207, 208), self.parts()):
                    row[pid] += n
            return p, t, b

    for retry, dim in ((False, False), (False, True), (True, False)):
        pc = quiet(Falling(random.Random(1), []))
        pc.retry, pc.dim = retry, dim
        got = ask(pc)
        check("an earlier drop cannot hide a monitor (retry %s, one hidden reading %s)" % (retry, dim), got == ("unclear", (), False), got)
    pc = quiet(Glance(random.Random(1), [(1.0, F, 0)]))
    pc.pace = 0.02
    pc.plug()
    start, first = z.parent_handles(), pc.spawn(6)
    pc.sleep(1)
    r = z.diagnose([], first, parent_start=start)
    check("selftest lets a five second monitor finish", r["kind"] == "program" and [p for _, p, _ in r["holders"]] == [101], r["kind"])

    class Repeat(s.FakePC):
        """The observer owns every other new handle on us. Older handles close until the extra 80."""
        def parent_handles(self):
            return max(53, len(self.held) // 2)

        def claims(self):
            p, t, b = super().claims()
            n = len(self.held) // 2
            for row in (p, b):
                row[102] -= n                              # the other real holder is hidden
                row[207] += n
                row[208] += max(0, 53 - n)
            return p, t, b

    class Fixed(Watcher):
        def parent_handles(self):
            return min(20, max(0, len(self.held) - 6))

    pair = [("1 of 2", F, 0), ("2 of 2", F, 0)]
    got = [ask(quiet(cls(random.Random(1), pair))) for cls in (Repeat, Fixed)]
    check("the extra 80 count new handles on us, never the same 20 twice", got == [("unclear", (), False), ("program", (0, 1), True)], got)

    got = ask(quiet(TwoMonitors(random.Random(1), split)), 40)
    check("handles from the first 40 that go away cannot hide a second monitor", got == ("unclear", (), False), got)
    got = ask(quiet(Flush(random.Random(1), [])))
    check("a monitor that lets go during the last look is not blamed", got == ("unclear", (), False), got)
    got = ask(quiet(Own(random.Random(1), [(1.0, F, 0)])))
    check("a monitor's own children cannot hide the handles on the parent", got == ("unclear", (), False), got)
    pc = quiet(s.FakePC(random.Random(1), [(1.0, F, 0)]))
    pc.parent_handles = lambda: 5 if pc.held else None
    got = ask(pc)
    check("Windows hid the count before the first test: no name", got == ("unclear", (), False), got)
    got = ask(quiet(Boundary(random.Random(1), [(1.0, 14, 0.5)])))
    check("own children crossing the age cutoff during a look are counted consistently", got == ("program", (0,), False), got)
    def reading(at, claims, count, rest, fresh):
        return dict(at=at, claims=[dict(zip((101, 102, 103), claims))], least=[count], most=[count],
                    all=[count], there=count, rest=[[rest], [rest]], running=6, spare={}, off=0, new=fresh, fresh=[fresh])

    calm = reading(0, (323, 328, 286), 121, 360, 15)
    before = reading(13, (353, 349, 331), 121, 460, 0)
    after = reading(34, (434, 436, 403), 201, 622, 80)
    group = [(136, 103, "c"), (134, 101, "a"), (124, 102, "b")]
    got = z._again(calm, before, after, 0, "process", [group], False)
    check("three share a leak: the remaining two gained 168, which fits neither 80 nor 242", got == [], got)

    got = ask(Drift(random.Random(1)))
    check("an innocent program that opens six handles every time is not blamed with two real ones", "INNOCENT" not in got[1], got)
    got = [ask(Flock(random.Random(i), [(1.0, F, 0)], i / 5.0)) for i in range(100)]
    check("an innocent program that keeps 20 of its own every 20 seconds is never named with the real one", {a[1] for a in got} <= {(), (0,)} and sum(a[1] == (0,) for a in got) >= 90, got)
    got = [ask(Flock(random.Random(i), [("1 of 2", F, 0), ("2 of 2", F, 0)], i / 5.0)) for i in range(100)]
    check("nor with two that share the leak", {a[1] for a in got} <= {(), (0, 1)} and sum(a[1] == (0, 1) for a in got) >= 95, got)
    got = [ask(Flock(random.Random(i), [(1.0, F, 0)], i / 5.0, 2 + i % 5)) for i in range(100)]
    check("nor when it keeps two to six handles on each of its own", {a[1] for a in got} <= {(), (0,)} and sum(a[1] == (0,) for a in got) >= 80, got)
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
        for i in range(100):
            pc = Mixed(i)
            pc.plug()
            z.claims_by_owner = no_list if blind else z.claims_by_owner
            kids = pc.spawn(6)
            pc.sleep(3)
            got.append(z.diagnose(earlier=kids)["kind"])
    check("a slow one lets go, and a third is kept by threads that Windows does not show: a driver is blamed at most 1 time in 200", got.count("driver") <= 1, got)
    got = []
    for blind in (0, 1):
        for i in range(60):
            pc = (Ring if i % 4 == 3 else Swap)(random.Random(i), 3.5 + i % 10)
            pc.each = 1 + i % 3
            pc.plug()
            z.claims_by_owner = no_list if blind else z.claims_by_owner
            kids = pc.spawn(6)
            pc.sleep(3)
            got.append(z.diagnose(earlier=kids)["kind"])
    check("a program keeps threads that Windows does not show, and lets go of old ones meanwhile: no driver is blamed", set(got) == {"unclear"}, got)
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
    got = pile(1200, 4, {4: 3000}, [4, 50])
    check("System started them: no hoarder and no instruction to close it", got[:2] == ([], 1) and "close or restart" not in got[2].lower(), got)
    got = alarm(["LEAKING", "healthy"], True)
    check("the alarm: the second six are let go, the first six are not. It does not call that healthy", got[:2] == (1, True), got)
    got = alarm(["unsure", "healthy"], True, some=2)
    check("the alarm: two of the first six are still there. It looks closer, and says so", got[:2] == (1, True), got)
    def ask_check(n, stay, refused=0, first=3):
        """check -n N: so many were still there after 3 seconds (first), and so many after 15 (stay)."""
        slept, said, old = [], io.StringIO(), sys.argv
        z.leak_test = lambda n=6, wait=3.0, keep=None: ("unsure" if first < n else "LEAKING", [(1, 2)] * first, [(1, 1)] * n, "")
        z._held = lambda k: ([(1, 2)] * stay, refused)
        z.time = type("Clock", (), {"time": staticmethod(lambda: 1e9), "sleep": staticmethod(slept.append), "strftime": staticmethod(lambda *a: "")})
        sys.argv = ["zombie_alarm.py", "check", "-n", str(n), "--json"]
        try:
            with contextlib.redirect_stdout(said):
                code = z.main()
        finally:
            sys.argv = old
        return code, json.loads(said.getvalue().split("JSON ")[1])["test"], sum(slept)
    got = [ask_check(40, 3), ask_check(40, 0), ask_check(40, 0, first=40), ask_check(6, 3), ask_check(6, 0, first=6), ask_check(40, 0, 2)]
    check("check with 30 or more: slow ones get 15 seconds, and then it is a leak or it is healthy. With 6 nobody waits", got == [(1, "LEAKING", 12.0), (0, "healthy", 12.0), (0, "healthy", 12.0), (2, "unsure", 0), (1, "LEAKING", 0), (2, "unsure", 12.0)], got)
    got = alarm(["unsure", "unsure"], False, some=1)
    check("the alarm: one of each six stays for 3 seconds, and the first one is gone by then. It looks closer", got[:2] == (1, True), got)
    got = alarm(["unsure", "healthy"], False, some=2)
    check("the alarm: they were only slow to go. It stays quiet", got[1] is False, got)
    old = [{"pid": 9000 + 4 * i, "parent": 50, "held_by": "program", "born": 5} for i in range(1200)]
    two = {"kind": "program", "how": "process", "holders": [(60, 50, "p50.exe"), (60, 60, "p60.exe")], "shared": True, "few": False, "left": 60, "why": ""}
    got = alarm(["LEAKING", "LEAKING"], True, says=two)
    check("the alarm: two programs hold them together. It does not say that closing one of them is enough", got[:2] == (1, True) and "All of them have to be closed" in "".join(got[3]) and "frees them" not in "".join(got[3]), got)
    got = alarm(["healthy"], False, old, ([{"pid": 50, "name": "p50.exe", "count": 1200, "how": "process", "rivals": []}], 0))
    check("the alarm: only the second look shows whose pile it is. It says so", got[:2] == (1, True) and "p50.exe" in "".join(got[2]), got)
    got = alarm(["healthy"], False, old, ([{"pid": 50, "name": "p50.exe", "count": 1200, "how": "process", "rivals": ["p60.exe [60]"]}], 0))
    check("the alarm: another program could be keeping them just as well. It says maybe, and tells which", "maybe" in "".join(got[2]) and "p60.exe" in "".join(got[2]) and "most likely" not in "".join(got[2]), got)
    got = alarm(["healthy"], False, old, ([{"pid": 4, "name": "System", "count": 1200, "rivals": []}], 0))
    check("the alarm reports the pile without telling anyone to close System", got[:2] == (1, True) and "Close or restart" not in got[3][0] and "A restart" in got[3][0], got)
    loose = [{"pid": 9000 + 4 * i, "parent": 1, "held_by": "loose", "born": 5} for i in range(1200)]
    got = alarm(["healthy"], False, loose)
    check("the alarm: 1,200 are kept and none of them has a handle. It says so", got[:2] == (1, True), got)
    got = alarm(["healthy"], False, loose[:20])
    check("the alarm: 20 of those are normal, so it stays quiet", got[:2] == (0, False), got)
    got = alarm(["healthy"], False, [], off=1200)
    check("the alarm: 1,200 are kept and all of them are off limits. It says so", got[:2] == (1, True), got)
    for n, f in real.items():
        setattr(z, n, f)
    k32, times, handles = z.k32, z._times, z._handles
    z.k32 = type("Kernel", (), {"OpenProcess": staticmethod(lambda *a: 777), "CloseHandle": staticmethod(lambda h: 1)})
    z.live, z._handles, z._times = lambda born=False: {}, lambda h: 2, lambda h: (0, 0)
    got = [z._held([(9000, 123)])]
    z._times = lambda h: (123, 0)
    got += [z._held([(9000, 123)]), z._held([(9000, 124)])]
    z._handles = lambda h: None
    silent = z._held([(9000, 123)])
    z.k32, z._times, z._handles, z.live = k32, times, handles, real["live"]
    check("Windows opens a test program and will not say when it was born: that is refused, not gone", got == [([], 1), ([(9000, 2)], 0), ([], 0)], got)
    check("Windows will not say how many handles are on a test program: that is refused, too", silent == ([], 1), silent)
    books, z._books = z._books, lambda look=None: ({9000: [1, None]}, [])
    try:
        got = z.kept_threads({9000})
    except OSError:
        got = "refused"
    z._books = books
    check("and the same for the claims on its threads", got == "refused", got)
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        z.say_test("unsure", [], [(9000, 1)] * 6, 6, 3.0, "Windows would not say what became of 6 of them")
        z.say_test("healthy", [], [(9000, 1)] * 6, 6, 3.0, "")
    z.leak_test = lambda n=6, wait=3.0, keep=None: ("unsure", [(1, 2)], [(1, 1)] * n, "Windows would not say what became of 39 of them")
    z._held, sys.argv, keep, out = lambda kids: ([(1, 2)], 39), ["zombie_alarm.py", "check", "-n", "40"], sys.argv, io.StringIO()
    z.time = type("Clock", (), {"sleep": staticmethod(lambda n: None), "time": staticmethod(lambda: 1e9), "strftime": staticmethod(lambda *a: "")})
    with contextlib.redirect_stdout(out):
        got = z.main()
    sys.argv = keep
    for n, f in real.items():
        setattr(z, n, f)
    check("check -n 40: the same", got == 2 and "0 thrown away, 39 not known" in out.getvalue() and "39 thrown away" not in out.getvalue() and "1 of 40 still held, 39 not known" in out.getvalue(), out.getvalue())
    keep = {n: getattr(z, n) for n in ("_books", "_times", "_image", "_parent", "_handles", "k32", "live")}
    z.k32 = type("Kernel", (), {"GetExitCodeProcess": staticmethod(lambda h, code: 1)})
    z._times, z._image, z._parent, z.live = lambda h: (5, 6), lambda h: "x", lambda h: 50, lambda born=False: {}
    z._books, z._handles = lambda look=None: [look(h, 9000 + h) for h in (4, 8, 12)] and ({9012: [1, None]}, [77]), lambda h: None if h == 4 else 2
    got = z.dead_pile()
    for n, f in keep.items():
        setattr(z, n, f)
    check("the pile: a dead program whose handles Windows will not count is off limits, and no evidence against anybody", [d["pid"] for d in got[0]] == [9008] and sorted(got[1]) == [77, 9004, 9012], got)
    piles_, out = [[{"pid": 9000 + 4 * i, "parent": 50, "held_by": "program", "born": 5} for i in range(120)], []], io.StringIO()
    z.dead_pile, z.piles = lambda: (piles_.pop(0), [], {}, 0), lambda dead, floor=100: ([], len(dead), [])
    z.diagnose = lambda *a, **k: {"kind": "none", "started": 30, "held": 0, "left": 0, "few": False, "how": "", "holders": [], "shared": False}
    with contextlib.redirect_stdout(out):
        got = z.cmd_who()
    for n, f in real.items():
        setattr(z, n, f)
    check("who: a pile that went away during the closer look is not reported any more", got == 0 and "Healthy. 0 dead" in out.getvalue(), (got, out.getvalue()))
    check("six that Windows will not talk about were not thrown away", "0 thrown away, 6 not known" in said.getvalue() and "6 thrown away  ->  healthy" in said.getvalue(), said.getvalue())
    said, z._held, z.fingerprint, finger = io.StringIO(), lambda kids: ([], len(kids)), lambda *a, **k: None, z.fingerprint
    z.leak_test = lambda n=6, wait=3.0, keep=None: ("LEAKING" if keep is not None else "healthy", [(1, 2)] * 6 if keep is not None else [], [(1, 1)] * 6, "")
    z.diagnose = lambda keep=None, earlier=(), again=True, parent_start=-1: {"kind": "program", "holders": [(60, os.getpid(), "python.exe")], "kids": [(2, 1)] * 60}
    z.time = type("Clock", (), {"sleep": staticmethod(lambda n: None), "time": staticmethod(lambda: 1e9)})
    with contextlib.redirect_stdout(said):
        got = z.cmd_selftest()
    z.fingerprint = finger
    for n, f in real.items():
        setattr(z, n, f)
    check("the selftest does not pass when Windows will not say what became of its programs", got == 1 and "would not say what became of 66" in said.getvalue(), said.getvalue())
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        z.say_hoarders([{"pid": 50, "name": "p50.exe", "count": 1200, "how": "process", "rivals": []}])
    check("a pile that stays after the likely holder is closed: that does not prove it innocent", "or somebody else holds them as well" in said.getvalue(), said.getvalue())
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        got = z.say_pile([], [], 0, [], 1200), z.say_pile([], [], 0, [], 40)
        some = [{"held_by": "program"}] * 50
        got += (z.say_pile(some, [], 50, [], 950), z.say_pile(some, [], 50, [], 100))
    check("the doctor: the same is a pile, and 40 of those are normal", got == (1, 0, 1, 0) and said.getvalue().count("Healthy") == 2 and "1200 dead" in said.getvalue(), (got, said.getvalue()))
    def doctor(kind, dead=(), off=0, hs=(), clears=False, named=True):
        word = "LEAKING" if kind in ("none", "slow") else kind
        reads([word], [30 if word == "LEAKING" else 0])
        z.diagnose = lambda earlier=(), parent_start=-1: {"kind": kind, "started": 60, "held": 60, "left": 0, "few": False, "why": "",
                                         "how": "process", "holders": [(0, 55, "slow.exe")] if kind == "slow" and named else [], "shared": False}
        first = (dead, range(off), {}, 0)
        snapshots = iter([first, ([], [], {}, 0) if clears else first])
        z.dead_pile = lambda: next(snapshots)
        z.piles = lambda rows: (hs, 0 if hs else sum(d["held_by"] != "loose" for d in rows), [])
        said = io.StringIO()
        with patch.object(z.time, "sleep"), contextlib.redirect_stdout(said):
            code = z.cmd_doctor(type("Args", (), {"n": 30, "wait": 3, "json": True, "quick": True}))
        return code, json.loads(said.getvalue().split("JSON ")[1]), said.getvalue()

    mixed = old[:99] + loose[:99]
    for dead, off in (([], 999), (mixed, 0), (old[:90], 90)):
        code, data, text = doctor("healthy", dead, off)
        check("doctor counts the whole pile of %d" % (len(dead) + off), code == 1 and data["kind"] == "unclear" and data["how"] == "pile" and "Healthy." not in text, text)
    got = doctor("healthy", mixed, clears=True)
    check("a mixed pile that clears on the second look is healthy", got[0] == 0 and got[1]["pile"] == 0, got)
    hs = [{"pid": 50, "name": "p50.exe", "count": 1200, "how": "process", "rivals": []}]
    code, data, text = doctor("slow", old, hs=hs)
    check("JSON separates the hoarder from the slow program", code == 1 and data["kind"] == "hoarder" and data["culprits"] == data["hoarders"] == hs and data["slow_holders"][0]["pid"] == 55, data)
    code, data, text = doctor("slow", mixed)
    check("a slow program and an unexplained pile", code == 1 and data["kind"] == "unclear" and not data["culprits"] and data["how"] == "pile", data)
    slow, plain = doctor("slow", mixed, named=False)[1], doctor("healthy", mixed)[1]
    check("an unnamed slow result beside a pile has its own empty list", slow.get("slow_holders") == [] and
          "slow_holders" not in plain and slow["kind"] == plain["kind"] == "unclear", (slow, plain))
    got = [doctor(kind) for kind in ("unsure", "none")]
    check("no answer on either test gives unsure in JSON", all(code == 2 and data["kind"] == "unsure" for code, data, text in got), got)
    for n, f in real.items():
        setattr(z, n, f)
    z.dead_pile, said = lambda: ([], list(range(1200)), {}, 0), io.StringIO()
    with contextlib.redirect_stdout(said):
        got = z.cmd_count(True)
    check("count: a pile gives exit code 1, and --json prints one line of JSON", got == 1 and '"off_limits": 1200' in said.getvalue(), (got, said.getvalue()))
    module = lambda name, *imports: {"file": name, "path": name, "company": "somebody", "version": "1", "date": "", "imports": imports, "tags": []}
    z.fingerprint = lambda *a, **k: ({b"D2d ": 1}, 300, 300)
    z.scan_modules = lambda extra=(): ([module("disk.sys", "IoVolumeDeviceToDosName"), module("guilty.sys", "IoVolumeDeviceToDosName", "PsSetCreateProcessNotifyRoutine"), module("other.sys", "PsSetCreateProcessNotifyRoutine")], 0)
    z.devices_for, info = lambda name: [], {}
    with contextlib.redirect_stdout(io.StringIO()):
        z.cmd_driver(known=True, info=info)
    check("the driver list: using the routine of the trace makes nobody the top suspect, unless it gets involved when programs start", info["top"] == ["guilty.sys"] and "disk.sys" not in info["suspects"], info)
    files = {"word.sys": b"prefixZLk4\0ZLk4suffix\0id_ZLk4\0ZLk41", "exact.sys": b"noZLk4\0\xffZLk4\x80",
             "code.sys": b"\x41\xb8ZLk4H\x8b\xcb", "stack.sys": b"\xc7\x44\x24AZLk4H\x8d"}
    z.scan_modules = real["scan_modules"]
    z.fingerprint = lambda *a, **k: ({b"ZLk4": 1}, 300, 300)
    with patch.object(z, "kernel_modules", return_value=files), patch.object(z, "open", lambda p, mode: io.BytesIO(files[p]), create=True), \
            patch.object(os.path, "getmtime", return_value=1e9), contextlib.redirect_stdout(io.StringIO()):
        z.cmd_driver(known=True, info=info)
    check("a tag counts when it stands alone or sits in code, and not inside a word", sorted(info["top"]) == ["code.sys", "exact.sys", "stack.sys"], info)
    me = os.getpid()
    def self_check(names):
        fake = {"kind": "program", "holders": [(60, p, "p.exe") for p in names], "kids": [], "shared": False}
        with patch.object(z, "diagnose", return_value=fake), patch.object(z, "fingerprint", return_value=None), \
                patch.object(z, "_held", return_value=([], 0)), patch.object(z.time, "sleep"), \
                patch.object(z, "leak_test", side_effect=[("LEAKING", [(1, 2)] * 6, [], ""), ("healthy", [], [], "")]), \
                contextlib.redirect_stdout(io.StringIO()):
            return z.cmd_selftest()
    got = [self_check(ids) for ids in ([me], [me, me + 1])]
    check("selftest must identify itself, not just put itself on a list", got == [0, 1], got)

    import bugs
    par = type("Parent", (), {"stdout": io.StringIO("9000\n"), "stdin": io.StringIO()})
    with patch.object(bugs.subprocess, "Popen", return_value=par), patch.object(bugs.k32, "OpenProcess", return_value=None), \
            patch.object(bugs, "KEPT", []), patch.object(bugs, "armed") as armed:
        try:
            bugs.innocent_parent(1)
        except OSError:
            pass
        check("a failed handle cannot arm innocent-parent", not armed.called and not bugs.KEPT, bugs.KEPT)

    with patch.object(bugs.k32, "OpenProcess", return_value=77), patch.object(bugs.k32, "CloseHandle") as close, \
            patch.object(bugs.k32, "GetExitCodeProcess", return_value=1), patch.object(bugs.time, "monotonic", side_effect=[0, 0, 2]), \
            patch.object(bugs, "NextThread", side_effect=[0x8000001A, 0x8000001A, 1]) as more:
        bugs.side_threads(9000)
    check("watch-side moves on when a command stays at 259", more.call_count == 1 and close.call_args[0] == (77,), more.call_count)

    import prove
    with patch.object(prove.subprocess, "Popen") as start, patch.object(prove, "first_line", return_value="ARMED 50"), \
            patch.object(prove.time, "sleep"):
        bug = start.return_value
        start.side_effect = [bug, OSError("second start failed")]
        try:
            prove.plant("split-proc")
        except OSError:
            pass
        check("a failed second start leaves no watcher behind", bug.kill.called and bug.wait.called, bug.mock_calls)

    def reply(*args, **kw):
        raw = "\u0141.exe\nJSON {}\n".encode("utf-8")
        return type("Reply", (), {"stdout": raw.decode(kw.get("encoding", "cp1252")), "stderr": ""})
    with patch.object(prove.subprocess, "run", reply), patch.dict(prove.LAST):
        try:
            got = prove.ask_tool("doctor", "--json") == {} and "\u0141.exe" in prove.LAST["said"]
        except UnicodeDecodeError:
            got = False
        check("the runner reads UTF-8 program names on a Western Windows PC", got, got)

    j = dict(test="LEAKING", kind="program", how="process", culprits=[{"pid": 50}])
    got = [prove.score("watch-proc", [50], dict(j, held=k, n=n))[2] for k, n in ((6, 6), (24, 30))]
    check("six gone and 24 held is a miss", got == [True, False], got)
    csv = ("planted,correct,named_ids,guilty_ids,kind,answer,test,held,n,seconds\n"
           "none,0,,,unsure,unsure,LEAKING,6,6,1\nnone,1,,,none,none,healthy,0,30,1\n")
    said = io.StringIO()
    with patch.object(prove, "open", side_effect=[io.StringIO(csv), OSError(), io.StringIO()], create=True), contextlib.redirect_stdout(said):
        prove.report_blind("")
    check("six starts plus 30 count as 36", "36 test programs were started and 6 stayed" in said.getvalue(), said.getvalue())
    for cond, how in (("one-each", "both"), ("split-proc", "process"), ("split-thread", "thread")):
        j = dict(test="LEAKING", kind="program", how=how, culprits=[{"pid": 50}, {"pid": 60}])
        got = [prove.score(cond, [50, 60], dict(j, shared=b))[2] for b in (False, True)]
        check("only shared counts for " + cond, got == [False, True], got)
    j = dict(test="LEAKING", kind="unclear", how="pile", culprits=[], slow_holders=[{"pid": 207}])
    got = prove.score("slow-watch", [50], j)
    check("a slow name beside a pile still counts in the record", got[1:] == ([207], False), got)
    j = dict(test="LEAKING", kind="slow", how="process", culprits=[])
    got = [prove.score("slow-watch", [50], dict(j, **change))[2] for change in (
        {}, dict(culprits=[{"pid": 50}]), dict(culprits=[{"pid": 50}] * 2), dict(culprits=[{"pid": 207}]),
        dict(test="healthy"), dict(how="thread"), dict(kind="unclear", how="pile", slow_holders=[]))]
    check("slow still needs LEAKING then slow/process and no wrong name", got == [True, True] + [False] * 5, got)
    got = prove.score("none", [], dict(test="healthy", kind="none", how="process", culprits=[]))
    check("a contradictory how is a miss", not got[2], got)
    check("System is expected for a driver handle even if the first test missed", prove.guilty("driver-handle", []) == [4], prove.guilty("driver-handle", []))
    with patch.object(prove, "service", return_value="STOPPED"), patch.object(prove, "ask_tool", return_value={"test": "healthy"}) as tool:
        prove.eliminate(["zleak1.sys"])
    check("driver trials use the recommended 40 programs", tool.call_args[0] == ("check", "-n", "40", "--json"), tool.call_args)
    plan = prove.blind_plan(type("Args", (), {"seed": 1, "n": 9, "drivers": 12}))
    first = min(plan.index(c) for c in prove.DRIVER_CONDS)
    check("all slow trials precede all drivers and none are lost", "slow-watch" not in plan[first:] and
          collections.Counter(plan) == collections.Counter(prove.CONDS * 9 + prove.DRIVER_CONDS * 12), plan)
    with patch.object(prove, "service", side_effect=["RUNNING", "STOPPED", "RUNNING"]):
        try:
            got = prove.decoys_up()
        except RuntimeError:
            got = "stopped"
    check("a missing look-alike stops the driver trial", got == "stopped", got)
    with patch.object(prove, "service", side_effect=["STOPPED", "STOPPED", "STOPPED"]), \
            patch.object(prove, "ask_tool", side_effect=[{"test": "unsure"}, {"test": "healthy"}]) as tool:
        try:
            got = prove.eliminate(["zleak1.sys", "zdecoy1.sys"])
        except RuntimeError:
            got = "stopped"
    check("a failed restart cannot make the next driver look guilty", got == "stopped" and tool.call_count == 1, got)
    csv = ("run,planted,noise,kind,how,suspects,marked_top,found,steps\n"
           "1,driver-ref,0,unsure,,,,,0\n2,driver-ref,0,driver,reference,zleak1.sys,,zleak1.sys,1\n")
    said = io.StringIO()
    with patch.object(prove, "open", side_effect=[io.StringIO(csv), OSError(), io.StringIO()], create=True), contextlib.redirect_stdout(said):
        prove.report_name("")
    row = next(line.split() for line in said.getvalue().splitlines() if line.startswith("driver-ref "))
    check("an empty driver result earns no mark and no guess", row[1:4] == ["2", "1", "1"] and "1 time in 0" not in said.getvalue(), row)

    csv = ("share_set,check,held,of,test,complete\n"
           "0.3,1,0,6,unsure,\n0.5,1,2,6,unsure,0\n0.7,1,2,6,unsure,1\n")
    said = io.StringIO()
    with patch.object(prove, "open", side_effect=[io.StringIO(csv), io.StringIO()], create=True), contextlib.redirect_stdout(said):
        prove.report_dose("")
    text = said.getvalue()
    check("a refused count is never a healthy dose or a complete sample", text.count("No fit.") == 2 and
          "healthy seen 1" not in text and "share set to 0.7: 1 tests, measured" in text, text)
    print("%s" % ("ALL OK" if not failed else "%d ARE BACK" % len(failed)))
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
