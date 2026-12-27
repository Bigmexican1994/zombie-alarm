# Proof

Does it find the leak, name the right one, and stay quiet on a healthy PC? Bugs were planted on purpose, and the tool was asked what was wrong without being told what was planted, if anything.

- **321 of 321 blind trials right.** With 95% confidence it is right at least **99.1%** of the time under these conditions.
- It named a program in 230 trials. In 230 of them it named only planted programs, never an innocent one.
- **16 of 16 driver line-ups** ended on the guilty driver, with three innocent look-alikes loaded beside it. How fast depends on what the driver leaves behind: see below.
- Tested file: `zombie_alarm.py`, sha256 `c95bd7a92a8b6face54f11e610e0890bc3be622c558db9db83107a870f1ca72d`. Both machines ran exactly that file.
- Every single trial is in [tests/results](tests/results).

## The planted bugs

A trial only counts as right if the quick test says the right word, the tool then says the right kind, **and** it names exactly the guilty programs, by id. One innocent name makes it wrong. The order is shuffled.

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
| NOT a leak: held for 10 seconds, then let go | not a leak | 12 of 12 | 9 of 9 | at least 86.7% |
| most let go after 10 seconds, 4 in 10 kept | names it, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| one lets go late (innocent), another keeps 4 in 10 | names only the second one | 12 of 12 | 9 of 9 | at least 86.7% |
| children kept by somebody other than their parent | "I cannot prove which", parent not named, real holder on the list | 12 of 12 | 9 of 9 | at least 86.7% |
| a driver that never gives its claim back | a driver | VM only | 12 of 12 | at least 77.9% |
| the same, plus the memory the real AMD leak left | a driver | VM only | 12 of 12 | at least 77.9% |
| the same, plus memory under its own tag | a driver | VM only | 12 of 12 | at least 77.9% |
| a driver that never closes its handles | a driver | VM only | 12 of 12 | at least 77.9% |

The limits are exact (Clopper-Pearson, one sided), with both machines pooled. 12 right out of 12 does not prove 100%. It proves at least 77.9%.

**Wrong answers:** none.

**Could it be luck?** Guessing among 10 possible answers would be right 1 time in 10, before even naming the right program. The chance of guessing 321 or more right out of 321 is less than 1 in 10^300.

**An innocent bystander** ran in 160 of the trials, opening and closing bursts of up to 200 handles at random moments. The tool was right in 160 of those and named the bystander 0 times.

## Why some of these bugs are so odd

An earlier version scored 480 of 480 on nine kinds of planted bug, and it still had real holes. A second AI model was asked to break it, twice. It reported 17 problems, and all 17 turned out to be real. Among them: a program that kept only a *side* thread was invisible, so an innocent driver got the blame. Two programs that shared a leak confused it. A program that was only slow to let go was called a leak.

All 480 tests had passed because none of them asked about those things. So every hole became a planted bug or a check of its own, the tool was fixed, and everything on this page was measured again from zero on the fixed version. The lesson is worth more than the number: a perfect score only covers the questions that were asked.

## Can luck fool it?

While this page was being made, the virtual machine caught one more: by pure luck, an innocent program opened as many handles as the test was looking for, and the search stopped too early. That is too rare to measure with a few hundred real trials. So `tests/simulate.py` runs the real naming code on made up PCs. Each one has 60 innocent programs that open and close handles all the time, some in big bursts. That is meant to be rougher than a normal PC.

```
3000 made up PCs each                        right   a list  no name   WRONG
one program holds everything                100.0%     0.0%     0.0%   0.00%
one keeps 4 in 10, lets the rest go late    100.0%     0.0%     0.0%   0.00%
one keeps 4 in 10, next to a slow one        99.0%     0.3%     0.7%   0.00%
two share them, half each                    99.6%     0.0%     0.4%   0.00%
three share them, a third each               83.6%     0.0%    16.3%   0.10%
a slow one that lets everything go          100.0%     0.0%     0.0%   0.00%
a holder that nobody can see                100.0%     0.0%     0.0%   0.03%
67 seconds. OK
```

*A list* means it said that more than one program fits, and the guilty one was on that list. Before this was fixed, one of these rows had an innocent program named in 4 out of 100.

## False alarms

With nothing planted, 126 test programs were started and 0 stayed held. So on a healthy PC the chance q that one closed test program is still held is at most 2.35%. The alarm needs 6 of 6 held, twice in a row, which is at most q^12 = 2.8e-20. **That last step assumes the six do not depend on each other.** The dose test below checks that for a planted leak, not for a healthy PC. Treat the tiny number as a model, and the 13.3% in the table as the hard fact.

## Finding the driver (virtual machine only)

```
TESTED: zombie_alarm.py sha256 c95bd7a92a8b6face54f11e610e0890bc3be622c558db9db83107a870f1ca72d
ON: Windows 10.0.26100, Python 3.12.8, running as a normal user (no admin), 2026-12-26 20:12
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
Background noise: in 8 of the runs another program was starting and exiting the whole time (360 to 372 of them per run).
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
DOSE TEST: a planted leak grabs only a share of new programs; the 3 second test (6 programs) runs many times.
If each program is grabbed independently with chance p, the number held out of 6 is Binomial(6, p), so:
   LEAKING (6 of 6) happens p^6 of the time, healthy (0 of 6) happens (1-p)^6, and the rest is 'unsure'.

share set to 0.3: 40 tests, measured p = 0.242
   held out of 6:   0:6  1:19  2:7  3:7  4:1  5:0  6:0
   binomial says:   0:7.6  1:14.5  2:11.6  3:4.9  4:1.2  5:0.2  6:0.0
   LEAKING seen 0, predicted 0.0 | healthy seen 6, predicted 7.6 | unsure seen 34, predicted 32.4
   fit: pure chance would look this far off or further 30% of the time (matches the model)

share set to 0.5: 40 tests, measured p = 0.479
   held out of 6:   0:1  1:3  2:10  3:16  4:7  5:2  6:1
   binomial says:   0:0.8  1:4.4  2:10.1  3:12.4  4:8.6  5:3.2  6:0.5
   LEAKING seen 1, predicted 0.5 | healthy seen 1, predicted 0.8 | unsure seen 38, predicted 38.7
   fit: pure chance would look this far off or further 72% of the time (matches the model)

share set to 0.7: 40 tests, measured p = 0.679
   held out of 6:   0:0  1:0  2:3  3:10  4:12  5:11  6:4
   binomial says:   0:0.0  1:0.6  2:2.9  3:8.3  4:13.1  5:11.1  6:3.9
   LEAKING seen 4, predicted 3.9 | healthy seen 0, predicted 0.0 | unsure seen 36, predicted 36.0
   fit: pure chance would look this far off or further 93% of the time (matches the model)

share set to 0.9: 40 tests, measured p = 0.908
   held out of 6:   0:0  1:0  2:0  3:1  4:0  5:19  6:20
   binomial says:   0:0.0  1:0.0  2:0.0  3:0.5  4:3.4  5:13.6  6:22.5
   LEAKING seen 20, predicted 22.5 | healthy seen 0, predicted 0.0 | unsure seen 20, predicted 17.5
   fit: pure chance would look this far off or further 7% of the time (matches the model)
```

## What this does not prove

- One real PC and one virtual machine, both Windows 11 (builds 26300 and 26100). Nothing here covers Windows 10.
- GitHub plants every program bug once more on Windows Server 2022 and 2025 at every change. Those runs are not counted above.
- The planted bugs were written by the same hands as the tool. A real leak can be stranger.
- The driver tests only ran in the virtual machine. The one real driver leak this tool came from was found by hand, before the tool existed.
- Rehearsals found and fixed bugs in the tool and in the planted bugs. Only the final, frozen version is counted above.
- One thing changed in the test kit after these runs: on a machine with fewer than 6 cores, the planted programs now pause between looks, so that they do not eat the whole machine. Both machines above have 6 or more.

## Run it yourself

```
python tests/prove.py blind --n 1         every bug once, about 5 minutes
python tests/prove.py blind --n 20        the real thing, about 90 minutes
python tests/prove.py dose                about 15 minutes
python tests/simulate.py                  made up PCs, about a minute
```

While a `watch-*` bug is planted it also holds every `cmd.exe` that you close yourself. It all goes away when the test ends.

The driver tests need a throwaway virtual machine in Windows test mode. Source and build script: `tests/driver/`. **Never load those drivers on a PC you care about.** They break Windows on purpose.
