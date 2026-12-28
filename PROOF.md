# Proof

Does it find the leak, name the right one, and stay quiet on a healthy PC? Bugs were planted on purpose, and the tool was asked what was wrong without being told what was planted, if anything.

- **383 of 384 blind trials right.** With 95% confidence it is right at least **98.8%** of the time under these conditions.
- In 273 trials it identified programs as holders. All those IDs belonged to planted programs. In 21 other trials it listed possibilities in `maybe` without identifying a holder.
- **16 of 16 driver line-ups** ended on the guilty driver, with three innocent look-alikes loaded beside it. How fast depends on what the driver leaves behind: see below.
- Tested file: `zombie_alarm.py`, sha256 `d99a12748d7b3aee2fbe6442c048edbefa888c5c4121312e2b3a091ae2065e62`. Both machines ran exactly that file.
- Every single trial is in [tests/results](tests/results). In the innocent-parent trials the `maybe` column has the ids that it listed as possible.

## The planted bugs

A trial only counts as right if the quick test says the right word with all six test programs held, or all thirty gone, the tool then says the right kind, **and** it names exactly the guilty programs, by id. One innocent name makes it wrong. Two programs that share a leak have to be reported as sharing it: "one of these" does not count. Where the right answer is that nobody can be proven guilty, it has to name nobody. The order is shuffled. Only the trials that need a clean start, `slow-watch` among them, all come before the first driver.

| Planted | The right answer | Real PC | Virtual machine | Proven, 95% confidence |
|---|---|---|---|---|
| nothing planted (a healthy PC) | healthy, nobody named | 12 of 12 | 9 of 9 | wrong at most 13.3% of the time |
| a program grabbing every new `cmd.exe` | names it, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| a program grabbing their first thread | names it, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| a program grabbing only their other threads | names it, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| a program hoarding its own dead children | names it, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| the same, by their threads | names it, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| the same, half and half | names it, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| two programs sharing one leak | names both, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| the same, by threads | names both, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| two programs: one keeps the closed programs, the other their threads | names both, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| NOT a leak: held for 10 seconds, then let go | not a leak | 12 of 12 | 9 of 9 | at least 86.7% |
| most let go after 10 seconds, 4 in 10 kept | names it, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| one lets go late (innocent), another keeps 4 in 10 | names only the second one | 12 of 12 | 9 of 9 | at least 86.7% |
| one lets go after 14 seconds (innocent), another keeps all | names only the second one | 12 of 12 | 9 of 9 | at least 86.7% |
| one starts 20 programs of its own every 20 seconds and keeps them (innocent), another keeps all | names only the second one | 12 of 12 | 9 of 9 | at least 86.7% |
| children kept by somebody other than their parent | "I cannot prove which", parent not named, real holder on the list | 12 of 12 | 9 of 9 | at least 86.7% |
| a driver that never gives its claim back | a driver | VM only | 12 of 12 | at least 77.9% |
| the same, plus the memory the real AMD leak left | a driver | VM only | 11 of 12 | at least 66.1% |
| the same, plus memory under its own tag | a driver | VM only | 12 of 12 | at least 77.9% |
| a driver that never closes its handles | a driver | VM only | 12 of 12 | at least 77.9% |

The limits are exact (Clopper-Pearson, one sided), with both machines pooled. 12 right out of 12 does not prove 100%. It proves at least 77.9%.

**Not right:** 1, and it named no innocent program.

- Virtual machine, trial 142. Planted: a driver that never gives its claim back, plus the memory the real AMD leak left. It said that it cannot tell, and named nobody. Its reason: *there is no handle on them that Windows shows me. But dead threads that it will not show me come and go together with them, so a program may be holding those.*

**Could it be luck?** Guessing among 11 possible answers would be right 1 time in 11, before even naming the right program. The chance of guessing 383 or more right out of 384 is less than 1 in 10^300.

**An innocent bystander** ran in 192 of the trials, opening and closing bursts of up to 200 handles at random moments. The tool was right in 191 of those and named the bystander 0 times.

## Why some of these bugs are so odd

An earlier version scored 480 of 480 on nine kinds of planted bug, and it still had real holes. A second AI model was asked to break it, over and over, and every problem that it reported was tried out before anything was changed. In thirteen rounds it reported 101, and nearly all of them turned out to be real. Among them: a program that kept only a *side* thread was invisible, so an innocent driver got the blame. Two programs that shared a leak confused it. A program that was only slow to let go was called a leak. An innocent program that let go after 14 seconds was named next to the real one, every time. So was one that keeps the programs it started itself, now and then. A leak that keeps one in four got past the quick look 1 time in 6.

Then the same model was asked to write the fixes itself. In four more rounds it handed over 115 edits to the tool, its tests and these pages. Each one was tried out before it went in, and two had to be repaired first. The version just before this one scored 380 of 384. After that run the model found seven more rare mistakes in it, so they were fixed and everything ran again. In its last round it left the tool alone.

All 480 tests had passed because none of them asked about those things. So every hole that was fixed got a planted bug or a check of its own (`tests/cases.py`), and everything on this page was measured again from zero on the fixed version. The lesson is worth more than the number: a perfect score only covers the questions that were asked.

## Can luck fool it?

The virtual machine caught one more on its own: by pure luck, an innocent program opened as many handles as the test was looking for, and the search stopped too early. That is too rare to measure with a few hundred real trials. So `tests/simulate.py` runs the real naming code on made up PCs. Each one has 60 innocent programs that open and close handles all the time, some in big bursts. On most of them other programs start and end all the time as well, up to 8 a second, and get grabbed like the test programs. On some, an innocent program keeps the ones it started itself. That is meant to be much rougher than a normal PC, so *no name* comes up a lot more often here than in the trials above.

```
3000 made up PCs each                        right   a list  no name   WRONG  innocent
one program holds everything                 81.6%     0.0%    18.4%   0.03%     0.03%
one holds all their threads                  85.8%     0.0%    14.2%   0.00%     0.00%
one keeps 4 in 10, lets the rest go late     64.6%     0.0%    35.4%   0.00%     0.00%
one keeps 4 in 10, next to a slow one        62.0%     0.0%    38.0%   0.00%     0.00%
one keeps 4 in 10, next to two slow ones     50.1%     0.0%    49.8%   0.03%     0.07%
one keeps 1 in 4, next to two slow ones      15.7%     0.0%    84.3%   0.07%     0.07%
one keeps 1 in 5, lets the rest go late       1.6%     0.0%    98.4%   0.00%     0.00%
one keeps 1 in 10, next to a slow one         0.0%     0.0%   100.0%   0.00%     0.00%
one keeps 1 in 20, lets the rest go           1.9%     0.0%    98.1%   0.00%     0.00%
one keeps all, next to a slow one (14 s)     69.3%     0.0%    30.6%   0.07%     0.07%
two share them, half each                    78.5%     0.0%    21.4%   0.03%     0.00%
two share their threads, half each           81.7%     0.0%    18.3%   0.00%     0.00%
three share them, a third each               60.6%     0.0%    39.2%   0.23%     0.03%
one holds the programs, one their threads    71.5%     0.0%    28.5%   0.00%     0.00%
one holds the programs AND their threads     74.1%     0.0%    25.9%   0.03%     0.03%
a slow one that lets everything go          100.0%     0.0%     0.0%   0.00%     0.00%
a slow one that grabs 1 in 10, lets all go  100.0%     0.0%     0.0%   0.00%     0.00%
a holder that nobody can see                100.0%     0.0%     0.0%   0.00%     0.00%
threads that Windows will not show          100.0%     0.0%     0.0%   0.00%     0.00%
the same, 6 in 10 are let go after 8 s      100.0%     0.0%     0.0%   0.00%     0.00%
a driver, with no handle at all             100.0%     0.0%     0.0%   0.00%     0.00%
a driver that keeps their threads            99.9%     0.0%     0.1%   0.00%     0.00%
857 seconds, with the rows side by side. OK
```

*A list* means it said "one of these, and I cannot tell which", and the guilty one was on that list. *Innocent* is the strict count: the name of an innocent program came up at all, even on such a list. Before this was fixed, one of these rows named an innocent program in 4 out of 100, and two of them were wrong every time.

**A monitor that watches the parent.** Picture an innocent program that takes a handle on the running parent of every program that starts. It gains as many claims as a real holder. An earlier version fell for that: on 200 made up PCs for each scenario, with a monitor that keeps each handle for a minute, it was named 117 times when three programs shared the leak, and 9 times when two did. This version counts the handles on itself. On the same made up PCs it was never named, in any of the 22 scenarios, whether it keeps a handle for five seconds or for a minute (`tests/parentwatch.py`). The price: next to one that keeps them for a minute, the tool cannot name a program that holds the closed ones either, and says that it cannot tell. On real Windows, next to a real monitor of the five second kind, one holder, two that share and three that share were each named exactly.

## False alarms

With nothing planted, 0 of 630 test programs were still held after 3 seconds. Assuming independent programs, the one sided 95% upper bound is about 0.47%. A delay can affect a whole run. Treating the 21 runs of 30 as independent instead gives an upper bound of 13.3% per run. The alarm checks again before opening a box. These results measure the quick test. They do not measure how often a box opens.

## Finding the driver (virtual machine only)

```
TESTED: zombie_alarm.py sha256 d99a12748d7b3aee2fbe6442c048edbefa888c5c4121312e2b3a091ae2065e62
ON: Windows 10.0.26100, Python 3.12.8, running as a normal user (no admin), 2026-12-28 09:18
INNOCENT LOOK-ALIKE DRIVERS LOADED THE WHOLE TIME: zdecoy1, zdecoy2, zdecoy3
NAMING TEST: one planted driver is loaded next to the innocent look-alikes. The full doctor runs, then its own
advice is followed to the letter: switch off the first suspect, run the check, go down the list until it turns healthy.

planted         runs  found it  marks ok   1st try     steps   what the data proves (95% confidence, exact binomial)
driver-ref         4         4         4         0       4.0   ends on the right driver at least 47% of the time
driver-d2d         4         4         4         0       2.0   ends on the right driver at least 47% of the time
driver-tag         4         4         4         4       1.0   ends on the right driver at least 47% of the time
driver-handle      4         4         4         0       4.0   ends on the right driver at least 47% of the time
ALL               16        16        16                       ends on the right driver at least 82.9% of the time

'marks ok' = the TOP SUSPECT mark landed only where the planted fingerprint really points:
   driver-ref and driver-handle leave nothing of their own behind, so the doctor must mark NOBODY and say so;
   driver-d2d leaves the D2d tag, which the innocent zdecoy2 can also make, so it may mark those two and no other;
   driver-tag leaves its own tag, so it must mark that one file and no other.
Background noise: in 8 of the runs another program was starting and exiting the whole time (453 to 649 of them per run).
   quiet runs: found it 8 of 8 | noisy runs: found it 8 of 8
Suspects listed per run: 4. A blind guess among them would be right on the first try 1 time in 4.
Runs that ended on the wrong driver or on none: 0.
```

Read this one carefully, because the four are not alike:

- The driver left memory under **its own tag**: 4 of 4 on the first try.
- It left the **`D2d` tag**, like the real AMD leak: never on the first try, always within 2. Two of the loaded drivers use that routine, the guilty one and an innocent one.
- It left **nothing of its own**: never on the first try, always within 4. The tool says so, marks nobody, and gives the list in no useful order. Switching them off one at a time finds the right one. That is a short list and a sure way to check it, **not** an identification.

## Dose test (real PC)

```
DOSE TEST: a planted leak grabs only a share of new programs; `check`, the 3 second test with 6 programs, runs many times.
If each program is grabbed independently with chance p, the number held out of 6 is Binomial(6, p), so:
   LEAKING (6 of 6) happens p^6 of the time, healthy (0 of 6) happens (1-p)^6, and the rest is 'unsure'.

share set to 0.3: 40 tests, measured p = 0.258
   held out of 6:   0:5  1:14  2:15  3:6  4:0  5:0  6:0
   binomial says:   0:6.7  1:13.9  2:12.1  3:5.6  4:1.5  5:0.2  6:0.0
   LEAKING seen 0, predicted 0.0 | healthy seen 5, predicted 6.7 | unsure seen 35, predicted 33.3
   fit: pure chance would look this far off or further 55% of the time (matches the model)

share set to 0.5: 40 tests, measured p = 0.533
   held out of 6:   0:0  1:4  2:8  3:11  4:11  5:5  6:1
   binomial says:   0:0.4  1:2.8  2:8.1  3:12.3  4:10.6  5:4.8  6:0.9
   LEAKING seen 1, predicted 0.9 | healthy seen 0, predicted 0.4 | unsure seen 39, predicted 38.7
   fit: pure chance would look this far off or further 97% of the time (matches the model)

share set to 0.7: 40 tests, measured p = 0.671
   held out of 6:   0:0  1:1  2:3  3:8  4:11  5:16  6:1
   binomial says:   0:0.1  1:0.6  2:3.2  3:8.6  4:13.2  5:10.7  6:3.6
   LEAKING seen 1, predicted 3.6 | healthy seen 0, predicted 0.1 | unsure seen 39, predicted 36.3
   fit: pure chance would look this far off or further 29% of the time (matches the model)

share set to 0.9: 40 tests, measured p = 0.938
   held out of 6:   0:0  1:0  2:0  3:0  4:2  5:11  6:27
   binomial says:   0:0.0  1:0.0  2:0.0  3:0.2  4:1.8  5:10.9  6:27.2
   LEAKING seen 27, predicted 27.2 | healthy seen 0, predicted 0.0 | unsure seen 13, predicted 12.8
   fit: pure chance would look this far off or further 90% of the time (matches the model)
```

## What this does not prove

- One real PC and one virtual machine, both Windows 11 (builds 26300 and 26100). Nothing here covers Windows 10.
- GitHub plants every program bug once more on Windows Server 2022 and 2025 at every change. Those runs are not counted above.
- The planted bugs were written by the same hands as the tool. A real leak can be stranger.
- The driver tests only ran in the virtual machine. The one real driver leak this tool came from was found by hand, before the tool existed.
- Rehearsals found and fixed bugs in the tool and in the planted bugs. Only the final, frozen version is counted above.
- A slow program next to an old pile is not in these trials. Broken drivers leave a pile behind until the next restart, and then the overall verdict is that pile, not the slow program. In the run before this one that cost 3 trials. Since then every `slow-watch` trial runs before the first driver, and the mix of both is only covered by `tests/cases.py`.
- The other AI model checked the tool, its setup scripts and everything in `tests` except the source of the test drivers. It could not run the real trials itself.

## Run it yourself

```
python tests/prove.py blind --n 1         every bug once, about 10 minutes
python tests/prove.py blind --n 20        the real thing, almost four hours
python tests/prove.py dose                about 10 minutes
python tests/simulate.py                  made up PCs, about 25 minutes
python tests/cases.py                     the old mistakes, a few seconds
```

While a `watch-*` bug is planted it also holds every `cmd.exe` that you close yourself. It all goes away when the test ends.

The driver tests need a throwaway virtual machine in Windows test mode. Source and build script: `tests/driver/`. **Never load those drivers on a PC you care about.** They break Windows on purpose.
