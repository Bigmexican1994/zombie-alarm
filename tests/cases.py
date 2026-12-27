"""The corner cases that once fooled this tool, each on a made up PC:  python tests/cases.py

Every one of these is a mistake an earlier version really made. A second AI model was asked to break the tool, and
it found them. simulate.py asks "how often can luck fool it". This asks "do the old mistakes stay fixed".
Takes a few seconds. Starts nothing, needs no admin. Exits with 1 when one of them is back."""
import contextlib, io, os, random, sys
import simulate as s
z, F, failed = s.z, s.FOREVER, []
real = {n: getattr(z, n) for n in ("_spawn", "_held", "claims_by_owner", "pool_tags", "live", "kept_threads", "time")}


def check(name, good, said):
    print("%s  %s" % ("ok  " if good else "FAIL", name) + ("" if good else "\n        it said: %s" % (said,)), flush=True)
    failed.extend([] if good else [name])


def ask(pc, first=6):
    """The closer look, on this made up PC. Returns (kind, who was named: guilty numbers, or INNOCENT, shared)."""
    z._spawn, z._held, z.claims_by_owner, z.pool_tags, z.live, z.kept_threads = pc.spawn, pc.still, pc.claims, pc.tags, pc.programs, pc.threads
    z.time = type("Clock", (), {"time": staticmethod(lambda: pc.now), "sleep": staticmethod(pc.sleep)})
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


def pile(n, parent, claims, running):
    """n dead programs, all started by `parent`, and who has how many claims. Returns (hoarders named, exit code, text)."""
    z.live = lambda born=False: {p: (1 if born else "p%d.exe" % p) for p in running}
    z.claims_by_owner = lambda: (claims, {}, claims)
    dead, out = [{"pid": 9000 + 4 * i, "parent": parent, "held_by": "program", "born": 5} for i in range(n)], io.StringIO()
    hs, others, maybe = z.piles(dead)
    with contextlib.redirect_stdout(out):
        code = z.say_pile(dead, hs, others, maybe)
    return [h["pid"] for h in hs], code, out.getvalue()


def main():
    many = [random.Random(i) for i in range(40)]
    got = {ask(s.FakePC(r, [(1.0, F, 0), (1.0, 14, 0)])) for r in many}
    check("one keeps them all, another lets go after 14 seconds: only the first is named", got == {("program", (0,), False)}, got)
    got = {ask(s.FakePC(r, [(1.0, F, 0)], "hidden threads")) for r in many}
    check("a program holds threads that Windows will not show: no driver is blamed", got == {("unclear", (), False)}, got)
    got = {ask(s.FakePC(r, [], "nothing"))[0] for r in many}
    check("a real driver leak is still blamed on a driver", got <= {"driver", "unclear"} and "driver" in got, got)
    got = {ask(KeepsTheFirst12(r, [(1.0, 8, 0)]), 12)[0] for r in many}
    check("the first 12 are kept for good, the later ones are not: that is never called slow or healthy", got == {"unclear"}, got)
    pcs = [s.FakePC(r, [(1.0, 14, 0), (0.1, F, 0)]) for r in many]
    said = [ask(pc) for pc in pcs]
    got = {a for a, pc in zip(said, pcs) if any(t == F for u in pc.held.values() for _, t in u)}      # by luck it can keep none at all
    check("only 1 in 10 is kept, next to a slow one: a leak, and nobody is named", got == {("unclear", (), False)}, got)
    got = {ask(s.FakePC(r, [(1.0, 14, 0.1)])) for r in many}
    check("one keeps 1 in 10 and lets the rest go: a leak, no driver is blamed", got == {("unclear", (), False)}, got)
    got = {ask(s.FakePC(r, [(1.0, 8, 0.03)]))[0] for r in many}
    check("one or two of all are kept for good: that is not called harmless", got <= {"unclear", "slow"} and "unclear" in got, got)
    got = ask(Drift(random.Random(1)))
    check("an innocent program that opens six handles every time is not blamed with two real ones", "INNOCENT" not in got[1], got)
    for n, f in real.items():
        setattr(z, n, f)
    got = pile(1000, 50, {50: 1003, 4: 2200}, [4, 50, 60])
    check("a parent that holds its own 1,000 children is named, as the most likely one", got[0] == [50] and "most likely" in got[2], got)
    got = pile(1000, 50, {50: 950, 60: 1000, 4: 10}, [4, 50, 60])
    check("a parent with 950 other handles is not blamed for 1,000 children held elsewhere", got[0] == [] and got[1] == 1 and "p60.exe" in got[2], got)
    got = pile(1000, 50, {50: 1000, 60: 1000, 4: 10}, [4, 50, 60])
    check("two programs that fit equally well: both are listed, nobody is blamed", got[0] == [] and "p50.exe" in got[2] and "p60.exe" in got[2], got)
    many_run = [4] + list(range(50, 450))
    got = pile(100, 50, {50: 94, 60: 100}, many_run)
    check("a parent with 94 claims is not blamed for 100 children", got[0] == [] and "p60.exe" in got[2], got)
    got = pile(100, 50, {50: 100, 60: 100}, many_run)
    check("a parent that fits, next to another one that fits: the other one is shown, too", got[0] == [50] and "p60.exe" in got[2], got)
    got = pile(200, 77, {50: 100, 60: 100, 4: 200}, [4, 50, 60])
    check("Windows' own System process has enough handles by luck: that is no proof, and not a clean bill", got[1] == 1 and "proves nothing" in got[2], got)
    print("%s" % ("ALL OK" if not failed else "%d ARE BACK" % len(failed)))
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
