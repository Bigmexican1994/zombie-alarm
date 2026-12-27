"""Thousands of made up PCs in about a minute:  python tests/simulate.py [--n 1000] [--seed 1]

prove.py plants real bugs on a real PC, about 30 seconds each. This does the opposite: the PC is made up, and
only the naming part of zombie_alarm.py is real. That is the part where luck can fool it, because an innocent
program can happen to open the same number of handles at the same moment. So here every made up PC is a rough
one: 60 programs that open and close handles all the time, some of them in big bursts, next to the guilty one.

Counted for each kind of holder:
  right     exactly the guilty ones named, or a driver blamed when it was one
  a list    "one of these, and I cannot tell which", and the guilty one is on that list
  no name   "I cannot tell who"
  WRONG     an innocent program named as the one, a guilty one left out, or a driver blamed for a program
  innocent  the strict count: the name of an innocent program came up at all, even on such a list. A slow one
            that lets go of everything is innocent, too, when somebody else keeps them
It exits with 1 when WRONG passes 1 in 100, or "innocent" passes 2 in 100."""
import argparse, os, random, sys, time as clock_of_this_pc
sys.path.insert(0, os.environ.get("ZOMBIE_ALARM_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import zombie_alarm as z

FOREVER = float("inf")
WORDS = ("right", "a list", "no name", "WRONG")
# name: ([(share of the test programs it grabs, seconds until it lets go, share it keeps for good), ...], who is guilty, what it holds)
HOLDERS = {
    "one program holds everything":              ([(1.0, FOREVER, 0)], [0], "programs"),
    "one holds all their threads":               ([(1.0, FOREVER, 0)], [0], "threads"),
    "one keeps 4 in 10, lets the rest go late":   ([(1.0, 10, 0.4)], [0], "programs"),
    "one keeps 4 in 10, next to a slow one":      ([(1.0, 10, 0), (0.4, FOREVER, 0)], [1], "programs"),
    "one keeps 1 in 5, lets the rest go late":    ([(1.0, 14, 0.2)], [0], "programs"),
    "one keeps 1 in 10, next to a slow one":      ([(1.0, 14, 0), (0.1, FOREVER, 0)], [1], "programs"),
    "one keeps 1 in 20, lets the rest go":        ([(1.0, 8, 0.05)], [0], "programs"),
    "one keeps all, next to a slow one (14 s)":   ([(1.0, FOREVER, 0), (1.0, 14, 0)], [0], "programs"),
    "two share them, half each":                  ([("1 of 2", FOREVER, 0), ("2 of 2", FOREVER, 0)], [0, 1], "programs"),
    "two share their threads, half each":         ([("1 of 2", FOREVER, 0), ("2 of 2", FOREVER, 0)], [0, 1], "threads"),
    "three share them, a third each":            ([("1 of 3", FOREVER, 0), ("2 of 3", FOREVER, 0), ("3 of 3", FOREVER, 0)], [0, 1, 2], "programs"),
    "a slow one that lets everything go":         ([(1.0, 8, 0)], [], "programs"),
    "a holder that nobody can see":               ([], [], "programs"),
    "threads that Windows will not show":         ([(1.0, FOREVER, 0)], [], "hidden threads"),
    "a driver, with no handle at all":            ([], ["driver"], "nothing"),
}


class FakePC:
    """Stands in for Windows. Everything the tool asks is answered from here, on a made up clock."""
    def __init__(self, rng, holders, what="programs"):
        self.what = what
        self.rng, self.now, self.next, self.held = rng, 1000.0, 50000, {}
        self.guilty = [101 + i for i in range(len(holders))]
        self.holders, self.seen, self.records = holders, len(holders) > 0, 700
        self.others = {4: 3000}
        self.others.update({200 + i: rng.randrange(0, 400) for i in range(60)})
        # how wild each innocent program is: most are calm, a few open and close handles in bursts
        self.wild = {p: rng.choice((0, 0, 0, 1, 1, 2, 5, 20, 100)) for p in self.others}
        # the guilty ones have a life of their own, too
        self.own, self.busy = {g: 150 for g in self.guilty}, {g: rng.choice((0, 0, 1, 2)) for g in self.guilty}
        self.stirred = self.now

    def stir(self):
        """Time went by: the innocent programs opened and closed some handles."""
        gone, self.stirred = self.now - self.stirred, self.now
        for p, w in self.wild.items():
            if w and self.rng.random() < min(1.0, gone / 3):
                self.others[p] = max(0, self.others[p] + self.rng.randint(-w, w))
        for g, w in self.busy.items():
            self.own[g] += self.rng.randint(-w, w)

    def sleep(self, seconds):
        self.now += seconds

    def spawn(self, n, keep=None):
        batch = []
        for _ in range(n):
            self.now += 0.02
            self.next += 4
            until = []
            for i, (share, secs, stays) in enumerate(self.holders):
                if isinstance(share, str):              # "2 of 3": every third one, and nobody else takes those
                    mine, of = int(share[0]), int(share[-1])
                    grabs = self.next // 4 % of == mine - 1
                else:
                    grabs = self.rng.random() < share
                if grabs:
                    until.append((i, FOREVER if self.rng.random() < stays else self.now + secs))
            self.held[self.next] = until
            batch.append((self.next, 1, 0))
        return batch

    def on(self, pid):
        return [i for i, t in self.held[pid] if t > self.now]

    def still(self, kids):
        rows = [(k[0], len(self.on(k[0])) if self.seen else 1) for k in kids]
        return [(p, 1 + n if self.what == "programs" else 1) for p, n in rows if n], 0

    def threads(self, pids):
        return {p: [1, len(self.on(p))] for p in pids if self.what == "threads" and self.on(p)}

    def claims(self):
        self.stir()
        t = dict(self.others)
        for g in self.guilty:
            t[g] = self.own[g]
        side = {p: n // 2 for p, n in t.items()}        # everybody has some handles to threads, or to programs, as well
        for pid in self.held:
            for i in self.on(pid):
                t[self.guilty[i]] += 1
        both = {p: t[p] + side[p] for p in t}
        return (t, side, both) if self.what == "programs" else (side, t, both)

    def tags(self):
        self.records += self.rng.choice((-2, -1, 0, 0, 0, 1, 2))
        return {b"Proc": self.records + sum(1 for p in self.held if self.on(p) or not self.seen)}

    def programs(self, born=False):
        return {p: (1 if born else "p%d.exe" % p) for p in list(self.others) + self.guilty}


def one(rng, holders, guilty, what="programs"):
    """One made up PC. Returns (what the answer was worth, did the name of an innocent program come up)."""
    pc = FakePC(rng, holders, what)
    z._spawn, z._held, z.claims_by_owner, z.pool_tags, z.live = pc.spawn, pc.still, pc.claims, pc.tags, pc.programs
    z.kept_threads = pc.threads
    z.time = type("Clock", (), {"time": staticmethod(lambda: pc.now), "sleep": staticmethod(pc.sleep)})
    first = pc.spawn(6)                                 # the 3 second test comes first, just as in real life
    pc.sleep(3)
    r = z.diagnose(earlier=first)
    named, kept = {p for _, p, _ in r["holders"]}, {i for u in pc.held.values() for i, t in u if t == FOREVER}
    want = {pc.guilty[i] for i in guilty if i in kept}  # one that keeps 1 in 20 may have kept none this time
    blamed = bool(named - (set(pc.guilty) if r["kind"] == "slow" else want))        # who let go of them all is innocent, too
    if "driver" in guilty or r["kind"] == "driver":
        return ("right" if "driver" in guilty and r["kind"] == "driver" else "WRONG" if named or "driver" not in guilty else "no name"), blamed
    if r["kind"] in ("slow", "none") and pc.seen:       # nothing is leaking: naming the slow one is right, too
        return ("right" if not want and not blamed else "WRONG"), blamed
    if not named:
        return ("right" if not want else "no name"), blamed
    if named == want:
        return "right", blamed
    return ("a list" if not r["shared"] and len(named) > 1 and want and want <= named else "WRONG"), blamed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=3000, help="made up PCs for each kind of holder")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    t0, bad = clock_of_this_pc.time(), False
    print("%-42s %7s %8s %8s %7s %9s" % (("%d made up PCs each" % a.n,) + WORDS + ("innocent",)))
    for name, (holders, guilty, what) in HOLDERS.items():
        rng = random.Random("%d %s" % (a.seed, name))
        got = [one(rng, holders, guilty, what) for _ in range(a.n)]
        words, blamed = [w for w, _ in got], sum(b for _, b in got)
        print("%-42s %6.1f%% %7.1f%% %7.1f%% %6.2f%% %8.2f%%" % (name, *(100.0 * words.count(w) / a.n for w in WORDS), 100.0 * blamed / a.n), flush=True)
        bad = bad or words.count("WRONG") > 0.01 * a.n or blamed > 0.02 * a.n
    print("%.0f seconds. %s" % (clock_of_this_pc.time() - t0, "TOO OFTEN WRONG" if bad else "OK"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
