"""Thousands of made up PCs in a few minutes:  python tests/simulate.py [--n 1000] [--seed 1]

prove.py plants real bugs on a real PC, about 30 seconds each. This does the opposite: the PC is made up, and
only the naming part of zombie_alarm.py is real. That is the part where luck can fool it, because an innocent
program can happen to open the same number of handles at the same moment. So here every made up PC is a rough
one: 60 programs that open and close handles all the time, some of them in big bursts, next to the guilty one. On more
than half of them other programs start and end all the time as well, up to 8 every second, and get grabbed like the test programs.
On one in four, 20 to 150 more start all at once in the middle of the test, and on some PCs part of all those are off limits.
On one in four, an innocent program starts a few dozen programs of its own every now and then, and keeps every one of them,
sometimes with up to five handles on each, or not the same number on every one.

Counted for each kind of holder:
  right     exactly the guilty ones named, or a driver blamed when it was one
  a list    "one of these, and I cannot tell which", and the guilty one is on that list
  no name   "I cannot tell who"
  WRONG     an innocent program named as the one, a guilty one left out, or a driver blamed for a program
  innocent  the strict count: the name of an innocent program came up at all, even on such a list. A slow one
            that lets go of everything is innocent, too, when somebody else keeps them
It exits with 1 when WRONG or "innocent" passes 1 in 200 in any row. That needs 1,000 made up PCs or more in each row. With fewer it cannot say OK."""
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
    "one keeps 4 in 10, next to two slow ones":   ([(0.4, FOREVER, 0), (1.0, 8, 0), (1.0, 14, 0)], [0], "programs"),
    "one keeps 1 in 4, next to two slow ones":    ([(0.25, FOREVER, 0), (1.0, 8, 0), (1.0, 14, 0)], [0], "programs"),
    "one keeps 1 in 5, lets the rest go late":    ([(1.0, 14, 0.2)], [0], "programs"),
    "one keeps 1 in 10, next to a slow one":      ([(1.0, 14, 0), (0.1, FOREVER, 0)], [1], "programs"),
    "one keeps 1 in 20, lets the rest go":        ([(1.0, 8, 0.05)], [0], "programs"),
    "one keeps all, next to a slow one (14 s)":   ([(1.0, FOREVER, 0), (1.0, 14, 0)], [0], "programs"),
    "two share them, half each":                  ([("1 of 2", FOREVER, 0), ("2 of 2", FOREVER, 0)], [0, 1], "programs"),
    "two share their threads, half each":         ([("1 of 2", FOREVER, 0), ("2 of 2", FOREVER, 0)], [0, 1], "threads"),
    "three share them, a third each":            ([("1 of 3", FOREVER, 0), ("2 of 3", FOREVER, 0), ("3 of 3", FOREVER, 0)], [0, 1, 2], "programs"),
    "one holds the programs, one their threads":  ([(1.0, FOREVER, 0), (1.0, FOREVER, 0)], [0, 1], "one each"),
    "one holds the programs AND their threads":   ([(1.0, FOREVER, 0)], [0], "both"),
    "a slow one that lets everything go":         ([(1.0, 8, 0)], [], "programs"),
    "a slow one that grabs 1 in 10, lets all go": ([(0.1, 8, 0)], [], "programs"),
    "a holder that nobody can see":               ([], [], "programs"),
    "threads that Windows will not show":         ([(1.0, FOREVER, 0)], [], "hidden threads"),
    "the same, 6 in 10 are let go after 8 s":     ([(1.0, 8, 0.4)], [], "hidden threads"),
    "a driver, with no handle at all":            ([], ["driver"], "nothing"),
    "a driver that keeps their threads":          ([], ["driver"], "bare threads"),
}


# how many claims a holder has on each program that it grabs: (on the program, on its thread). "one each": the first one this, the second one that
KINDS = {"programs": [(1, 0)], "threads": [(0, 1)], "both": [(1, 1)], "one each": [(1, 0), (0, 1)], "hidden threads": [(0, 0)], "nothing": [(0, 0)], "bare threads": [(0, 0)]}


class FakePC:
    """Stands in for Windows. Everything the tool asks is answered from here, on a made up clock."""
    def __init__(self, rng, holders, what="programs"):
        self.what, self.kinds = what, (KINDS[what] * max(1, len(holders)))[:max(len(holders), len(KINDS[what]))]
        self.rng, self.now, self.next, self.held = rng, 1000.0, 50000, {}
        self.guilty = [101 + i for i in range(len(holders))]
        self.holders, self.seen = holders, len(holders) > 0
        self.others = {4: 3000}
        self.others.update({200 + i: rng.randrange(0, 400) for i in range(60)})
        # how wild each innocent program is: most are calm, a few open and close handles in bursts
        # Other programs start on their own, on some PCs many a second. Whoever grabs the test programs grabs those, too.
        # And on some PCs an innocent program (200) keeps its own children, or half of them, and another one (206) starts a whole flock at a time and keeps those
        self.rush, self.strange, self.hoards, self.loyal, self.kept = rng.choice((0, 0, 0, 0.3, 1, 3, 8)), [], rng.choice((0, 0, 0, 0.3)), rng.choice((1, 1, 0.5)), {200: 0, 206: 0}
        self.grip = {200: rng.choice((1, 1, 2)), 206: rng.choice((1, 1, 2, 3, 5))}         # how many handles those two keep on each of theirs
        self.uneven = rng.choice((1, 1, 1, 2, 3))       # and 206 keeps one or two more on every second or third one
        self.extra = {}
        self.flock = (rng.randint(5, 40), rng.uniform(5, 40)) if rng.random() < 0.25 else (0, FOREVER)
        self.takes_off = self.now + rng.random() * self.flock[1] if self.flock[0] else FOREVER
        self.shut, self.burst = rng.choice((0, 0, 0.1, 0.5)), self.now + 20 + rng.random() * 60 if rng.random() < 0.25 else FOREVER
        self.calm = self.rush < 1 and self.burst == FOREVER and not self.flock[0]
        self.wild = {p: rng.choice((0, 0, 0, 1, 1, 2, 5, 20, 100)) for p in self.others}
        # the guilty ones have a life of their own, too
        self.own, self.busy = {g: 150 for g in self.guilty}, {g: rng.choice((0, 0, 1, 2)) for g in self.guilty}
        self.stirred = self.now
        # how long this PC takes to start one program, and for one look at everything. Measured: 0.02 to 0.09 and 0.1 to 1.0
        self.stray = 695.0                              # dead threads that other programs hold. Measured: up to 11 more or less per look
        self.pace, self.look = rng.uniform(0.02, 0.1), rng.uniform(0.05, 0.5)
        self.sleep(20)                                  # whoever holds things has been at it before the test starts

    def stir(self):
        """Time went by: the innocent programs opened and closed some handles."""
        gone, self.stirred = self.now - self.stirred, self.now
        for p, w in self.wild.items():
            if w and self.rng.random() < min(1.0, gone / 3):
                self.others[p] = max(0, self.others[p] + self.rng.randint(-w, w))
        self.stray += self.rng.gauss(0, 4)
        for g, w in self.busy.items():
            self.own[g] += self.rng.randint(-w, w)

    def sleep(self, seconds):
        """Time goes by. Other programs start and end in it: (born, when it ends, who holds it until when, does its parent keep it, is it off limits, who started it)."""
        t, end = self.now, self.now + seconds
        if self.burst <= end:
            for _ in range(self.rng.randint(20, 150)):
                self.start(self.burst + self.rng.random() * 3, self.rng.random() * 30)
            self.burst = FOREVER
        while self.takes_off <= end:
            for _ in range(self.flock[0]):
                self.start(self.takes_off + self.rng.random(), self.rng.random() * 2, 206)
            self.takes_off += self.flock[1]
        while self.rush:
            t += self.rng.expovariate(self.rush)
            if t > end:
                break
            self.start(t, self.rng.random() * 2)
        self.now = end

    def start(self, t, runs, parent=0):
        parent = parent or (200 if self.rng.random() < self.hoards else self.rng.choice((201, 202, 203, 204, 205, 1)))      # 1 is gone by now
        keeps = parent == 206 or parent == 200 and self.rng.random() < self.loyal
        self.strange.append((t, t + runs, self.grabbed(self.rng.randrange(10 ** 6), t), keeps, self.rng.random() < self.shut, parent))
        self.extra[t] = (parent == 206) * (len(self.strange) % self.uneven)
        self.kept[parent] = self.kept.get(parent, 0) + keeps * (self.grip.get(parent, 1) + self.extra[t])

    def grabbed(self, number, now):
        """Who grabs the program that just started, and until when?"""
        until = []
        for i, (share, secs, stays) in enumerate(self.holders):
            if isinstance(share, str):                  # "2 of 3": every third one, and nobody else takes those
                grabs = number % int(share[-1]) == int(share[0]) - 1
            else:
                grabs = self.rng.random() < share
            if grabs:
                until.append((i, FOREVER if self.rng.random() < stays else now + secs))
        return until

    def rest(self):
        """The other dead programs that are still on the books: (born, claims on it, claims on its threads, who started it)."""
        out = []
        for born, ends, until, keeps, shut, parent in self.strange:
            who = [i for i, t in until if t > self.now]
            if ends <= self.now and (who or keeps or not self.seen):
                a, b = self.sums(who)
                out.append((None, 0, 0, 0) if shut else (born, keeps * (self.grip.get(parent, 1) + self.extra.get(born, 0)) + a + (not self.seen and self.what == "programs"), b, parent))
        return out

    def sums(self, who):
        """The claims that these holders have on one program: (on the program itself, on its thread)."""
        return sum(self.kinds[i][0] for i in who), sum(self.kinds[i][1] for i in who)

    def spawn(self, n, keep=None):
        batch = []
        for _ in range(n):
            self.sleep(self.pace)
            self.next += 4
            self.held[self.next] = self.grabbed(self.next // 4, self.now)
            batch.append((self.next, 1, 0))
        return batch

    def on(self, pid):
        return [i for i, t in self.held[pid] if t > self.now]

    def still(self, kids):
        rows = [(k[0], self.on(k[0])) for k in kids]
        return [(p, 1 + self.sums(who)[0] + (not self.seen and self.what == "programs")) for p, who in rows if who or not self.seen], 0

    def all_threads(self):
        """Windows' own count: the running ones, and the dead ones that somebody holds, shown or not."""
        return 9000 + int(self.stray) + ("threads" in self.what) * (
            sum(1 for p in self.held if self.on(p) or self.what == "bare threads") + sum(1 for x in self.strange if x[1] <= self.now and any(t > self.now for _, t in x[2])))

    def threads(self, pids, rest=None):
        if rest is not None:
            rest += self.rest()
        return {p: [1, n] for p, n in ((p, self.sums(self.on(p))[1]) for p in pids) if n or self.what == "bare threads"}

    def claims(self):
        self.sleep(self.look / 2)
        self.stir()
        t = dict(self.others)
        for g in self.guilty:
            t[g] = self.own[g]
        side = {p: n // 2 for p, n in t.items()}        # everybody has some handles to threads, or to programs, as well
        procs, threads = (side, t) if self.what == "threads" else (t, side)
        for p, n in self.kept.items():
            procs[p] = procs.get(p, 0) + n
        for until in list(self.held.values()) + [x[2] for x in self.strange]:
            for i, when in until:
                if when > self.now:
                    procs[self.guilty[i]] += self.kinds[i][0]
                    threads[self.guilty[i]] += self.kinds[i][1]
        both = {p: procs[p] + threads.get(p, 0) for p in procs}
        self.sleep(self.look / 2)
        return procs, threads, both

    def programs(self, born=False):
        new = [10 ** 6 + k for k, x in enumerate(self.strange) if x[0] <= self.now < x[1]]
        out = {p: (1 if born else "p%d.exe" % p) for p in list(self.others) + self.guilty + new}
        if born:
            out.update({p: int((self.strange[p - 10 ** 6][0] + z.EPOCH) * 1e7) for p in new})
        return out

    def parent_handles(self):
        return 0                                        # no handles on the running test script in this model

    def parents(self):
        return {10 ** 6 + k: x[5] for k, x in enumerate(self.strange) if x[0] <= self.now < x[1]}

    def plug(self):
        """From now on the tool talks to this PC."""
        z.parents, z.parent_handles = self.parents, self.parent_handles
        z._spawn, z._held, z.claims_by_owner, z.live, z.kept_threads = self.spawn, self.still, self.claims, self.programs, self.threads
        z.thread_objects, z.live_threads = self.all_threads, lambda: range(9000)
        z.time = type("Clock", (), {"time": staticmethod(lambda: self.now), "sleep": staticmethod(self.sleep)})


def one(rng, holders, guilty, what="programs"):
    """One made up PC. Returns (what the answer was worth, did the name of an innocent program come up)."""
    pc = FakePC(rng, holders, what)
    pc.plug()
    parent_start = z.parent_handles()
    first = pc.spawn(6)                                 # the 3 second test comes first, just as in real life
    pc.sleep(3)
    r = z.diagnose(earlier=first, parent_start=parent_start)
    named, kept = {p for _, p, _ in r["holders"]}, {i for u in pc.held.values() for i, t in u if t == FOREVER}
    want = {pc.guilty[i] for i in guilty if i in kept}  # one that keeps 1 in 20 may have kept none this time
    blamed = bool(named - (set(pc.guilty) if r["kind"] == "slow" else want))        # who let go of them all is innocent, too
    if r["kind"] in ("slow", "none") and (what in ("nothing", "bare threads") or not holders):
        return "WRONG", blamed                          # everything stays for good, and it said that all is well
    if "driver" in guilty or r["kind"] == "driver":
        return ("right" if "driver" in guilty and r["kind"] == "driver" else "WRONG" if named or "driver" not in guilty else "no name"), blamed
    if r["kind"] in ("slow", "none") and what == "hidden threads" and kept:
        return "WRONG", blamed                          # somebody keeps them, and it said that all is well
    if r["kind"] in ("slow", "none") and pc.seen:       # nothing is leaking: naming the slow one is right, too
        return ("right" if not want and not blamed else "WRONG"), blamed
    if not named:
        return ("right" if not want else "no name"), blamed
    if named == want:
        return ("right" if r["shared"] or len(want) == 1 else "a list"), blamed     # both are guilty, and it said that one of them is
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
        bad = bad or max(words.count("WRONG"), blamed) > 0.005 * a.n
    print("%.0f seconds. %s" % (clock_of_this_pc.time() - t0, "TOO OFTEN WRONG" if bad else "OK" if a.n >= 1000 else "Nothing stands out, but fewer than 1,000 a row prove nothing"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
