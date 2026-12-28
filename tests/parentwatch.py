"""An innocent monitor (207) that, for every program that starts, takes ONE handle on its running PARENT and keeps it 60 s."""
import os, sys, random
os.environ.setdefault("ZOMBIE_ALARM_DIR", sys.argv[1])
sys.path.insert(0, os.path.join(sys.argv[1], "tests")); sys.path.insert(0, sys.argv[1])
import simulate as s
N = int(sys.argv[2]); KEEP = float(sys.argv[3])
class PC(s.FakePC):
    def __init__(self, *a, **k):
        super().__init__(*a, **k); self.wild[207] = 0; self.starts = []
    def spawn(self, n, keep=None):
        b = super().spawn(n, keep); 
        t = self.now
        self.starts += [t - self.pace * (n - 1 - i) for i in range(n)]
        return b
    def parent_handles(self):
        return sum(1 for x in self.starts if x + KEEP > self.now)
    def claims(self):
        p, t, b = super().claims()
        more = self.parent_handles() + sum(1 for x in self.strange if x[0] <= self.now < x[0] + KEEP)
        p[207] = p.get(207, 0) + more; b[207] = p[207] + t.get(207, 0)
        return p, t, b
s.FakePC = PC
print("keeps the parent %g s, %d PCs each" % (KEEP, N))
for name, (h, g, w) in s.HOLDERS.items():
    rng = random.Random("7 " + name); got = []; alone = 0
    for _ in range(N):
        got.append(s.one(rng, h, g, w))
    words = [x for x, _ in got]
    print("%-42s" % name, *("%s %d" % (k, words.count(k)) for k in s.WORDS), "innocent", sum(b for _, b in got), flush=True)
