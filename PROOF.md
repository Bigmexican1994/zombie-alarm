# Proof

Does it find the leak, name the right one, and stay quiet on a healthy PC? Bugs were planted on purpose, and the tool was asked what was wrong without being told what was planted, if anything.

- **379 of 384 blind trials right.** With 95% confidence it is right at least **97.3%** of the time under these conditions.
- It named a program in 268 trials. In 268 of them it named only planted programs, never an innocent one.
- **16 of 16 driver line-ups** ended on the guilty driver, with three innocent look-alikes loaded beside it. How fast depends on what the driver leaves behind: see below.
- Tested file: `zombie_alarm.py`, sha256 `acede399a25a67c369ffe7bca38405319320b37bbd7a5e5f95d52d5fab267751`. Both machines ran exactly that file.
- Every single trial is in [tests/results](tests/results). In the innocent-parent trials the `maybe` column has the ids that it listed as possible.

## The planted bugs

A trial only counts as right if the quick test says the right word, the tool then says the right kind, **and** it names exactly the guilty programs, by id. One innocent name makes it wrong. Where the right answer is that nobody can be proven guilty, it has to name nobody. The order is shuffled.

| Planted | The right answer | Real PC | Virtual machine | Proven, 95% confidence |
|---|---|---|---|---|
| nothing planted (a healthy PC) | healthy, nobody named | 12 of 12 | 9 of 9 | wrong at most 13.3% of the time |
| a program grabbing every new `cmd.exe` | names it, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| a program grabbing their first thread | names it, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| a program grabbing only their other threads | names it, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| a program hoarding its own dead children | names it, nobody else | 11 of 12 | 9 of 9 | at least 79.3% |
| the same, by their threads | names it, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| the same, half and half | names it, nobody else | 10 of 12 | 9 of 9 | at least 72.9% |
| two programs sharing one leak | names both, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| the same, by threads | names both, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| two programs: one keeps the closed programs, the other their threads | names both, nobody else | 12 of 12 | 9 of 9 | at least 86.7% |
| NOT a leak: held for 10 seconds, then let go | not a leak | 12 of 12 | 9 of 9 | at least 86.7% |
| most let go after 10 seconds, 4 in 10 kept | names it, nobody else | 11 of 12 | 9 of 9 | at least 79.3% |
| one lets go late (innocent), another keeps 4 in 10 | names only the second one | 11 of 12 | 9 of 9 | at least 79.3% |
| one lets go after 14 seconds (innocent), another keeps all | names only the second one | 12 of 12 | 9 of 9 | at least 86.7% |
| one starts 20 programs of its own every 20 seconds and keeps them (innocent), another keeps all | names only the second one | 12 of 12 | 9 of 9 | at least 86.7% |
| children kept by somebody other than their parent | "I cannot prove which", parent not named, real holder on the list | 12 of 12 | 9 of 9 | at least 86.7% |
| a driver that never gives its claim back | a driver | VM only | 12 of 12 | at least 77.9% |
| the same, plus the memory the real AMD leak left | a driver | VM only | 12 of 12 | at least 77.9% |
| the same, plus memory under its own tag | a driver | VM only | 12 of 12 | at least 77.9% |
| a driver that never closes its handles | a driver | VM only | 12 of 12 | at least 77.9% |

The limits are exact (Clopper-Pearson, one sided), with both machines pooled. 12 right out of 12 does not prove 100%. It proves at least 77.9%.

**Not right:** 5. Each time it said that it cannot tell, and named nobody. They count as misses, because the right answer was there to be found. (The reasons are quoted from the tool's own output. That output is not in the raw files, because it lists what was running on that PC.)

- Real PC, trial 9. Planted: a program hoarding its own dead children. It named nobody. Its reason: *9 running programs hold enough claims for all or most of them.* The real one was first on that list.
- Real PC, trial 12. Planted: the same, half and half. It named nobody. Its reason: *21 running programs hold enough claims for all or most of them.* The real one was first on that list.
- Real PC, trial 18. Planted: the same, half and half. It named nobody. Its reason: *21 running programs hold enough claims for all or most of them.* The real one was first on that list.
- Real PC, trial 89. Planted: one lets go late (innocent), another keeps 4 in 10. It named nobody. Its reason: *only 13 of 60 stayed. That is a leak, but too few to tell a holder from somebody who opened a few handles by chance.*
- Real PC, trial 159. Planted: most let go after 10 seconds, 4 in 10 kept. It named nobody. Its reason: *other programs start and end so fast right now that I cannot tell them from my own. Try again when this PC is calmer.*

**Could it be luck?** Guessing among 11 possible answers would be right 1 time in 11, before even naming the right program. The chance of guessing 379 or more right out of 384 is less than 1 in 10^300.

**An innocent bystander** ran in 192 of the trials, opening and closing bursts of up to 200 handles at random moments. The tool was right in 190 of those and named the bystander 0 times.

## Why some of these bugs are so odd

An earlier version scored 480 of 480 on nine kinds of planted bug, and it still had real holes. A second AI model was asked to break it, over and over, and every problem that it reported was tried out before anything was changed. In thirteen rounds it reported 101, and nearly all of them turned out to be real. It never ran out: the last two rounds brought up fifteen more. One of those is a wrong name, and it takes a kind of program that was not found on the PC these numbers come from (see the end of the next part). So the tool stayed as it is, and what is left of them is under Limits in the README. Among them: a program that kept only a *side* thread was invisible, so an innocent driver got the blame. Two programs that shared a leak confused it. A program that was only slow to let go was called a leak. An innocent program that let go after 14 seconds was named next to the real one, every time. So was one that keeps the programs it started itself, now and then. A leak that keeps one in four got past the quick look 1 time in 6.

All 480 tests had passed because none of them asked about those things. So every hole became a planted bug or a check of its own (`tests/cases.py`), the tool was fixed, and everything on this page was measured again from zero on the fixed version. The lesson is worth more than the number: a perfect score only covers the questions that were asked.

## Can luck fool it?

The virtual machine caught one more on its own: by pure luck, an innocent program opened as many handles as the test was looking for, and the search stopped too early. That is too rare to measure with a few hundred real trials. So `tests/simulate.py` runs the real naming code on made up PCs. Each one has 60 innocent programs that open and close handles all the time, some in big bursts. On most of them other programs start and end all the time as well, up to 8 a second, and get grabbed like the test programs. On some, an innocent program keeps the ones it started itself. That is meant to be much rougher than a normal PC, so *no name* comes up a lot more often here than in the trials above.

```
3000 made up PCs each                        right   a list  no name   WRONG  innocent
one program holds everything                 83.0%     0.0%    17.0%   0.00%     0.00%
one holds all their threads                  85.8%     0.0%    14.2%   0.00%     0.00%
one keeps 4 in 10, lets the rest go late     68.1%     0.0%    31.9%   0.00%     0.00%
one keeps 4 in 10, next to a slow one        62.0%     0.0%    38.0%   0.00%     0.00%
one keeps 4 in 10, next to two slow ones     50.1%     0.0%    49.8%   0.03%     0.07%
one keeps 1 in 4, next to two slow ones      15.7%     0.0%    84.3%   0.07%     0.07%
one keeps 1 in 5, lets the rest go late       1.6%     0.0%    98.4%   0.00%     0.00%
one keeps 1 in 10, next to a slow one         0.0%     0.0%   100.0%   0.00%     0.00%
one keeps 1 in 20, lets the rest go           1.9%     0.0%    98.1%   0.00%     0.00%
one keeps all, next to a slow one (14 s)     69.3%     0.0%    30.6%   0.07%     0.07%
two share them, half each                    78.6%     0.0%    21.3%   0.03%     0.00%
two share their threads, half each           81.7%     0.0%    18.3%   0.00%     0.00%
three share them, a third each               61.1%     0.0%    38.6%   0.30%     0.03%
one holds the programs, one their threads    71.5%     0.0%    28.5%   0.00%     0.00%
one holds the programs AND their threads     75.2%     0.0%    24.8%   0.00%     0.00%
a slow one that lets everything go          100.0%     0.0%     0.0%   0.00%     0.00%
a slow one that grabs 1 in 10, lets all go  100.0%     0.0%     0.0%   0.00%     0.00%
a holder that nobody can see                100.0%     0.0%     0.0%   0.00%     0.00%
threads that Windows will not show          100.0%     0.0%     0.0%   0.00%     0.00%
the same, 6 in 10 are let go after 8 s      100.0%     0.0%     0.0%   0.00%     0.00%
a driver, with no handle at all             100.0%     0.0%     0.0%   0.00%     0.00%
a driver that keeps their threads            99.9%     0.0%     0.1%   0.00%     0.00%
209 seconds, with the rows side by side. OK
```

*A list* means it said "one of these, and I cannot tell which", and the guilty one was on that list. *Innocent* is the strict count: the name of an innocent program came up at all, even on such a list. Before this was fixed, one of these rows named an innocent program in 4 out of 100, and two of them were wrong every time.

**One wrong name is still open.** Picture an innocent program that takes a handle on the *parent* of every program that starts, and keeps it for a minute. It gains exactly as many claims as a holder would. On 200 made up PCs with such a program and a leak that three others share, the innocent one was named 117 times. With a leak that two share it was 9 times, and with a holder that Windows does not show at all, 126. Next to a single holder it mostly ended on the "one of these" list. On the real PC above, 200 programs were started and nothing took a handle on their parent. How common such a program is elsewhere, nobody knows.

## False alarms

With nothing planted, 630 test programs were started and 0 were still held after 3 seconds. So on a healthy PC the chance that one closed test program is still held by then is at most 0.47% (95% confidence), if each one stands for itself. They came in 21 runs of 30, and one delay can hit a whole run. Counted that way, all that is proven is that at most 13% of the runs would see one. One that is still held opens no box. It makes the alarm look closer, and only what is kept for good counts then. In the blind trials a healthy PC was called healthy 21 of 21 times.

## Finding the driver (virtual machine only)

```
TESTED: zombie_alarm.py sha256 acede399a25a67c369ffe7bca38405319320b37bbd7a5e5f95d52d5fab267751
ON: Windows 10.0.26100, Python 3.12.8, running as a normal user (no admin), 2026-12-27 17:59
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
Background noise: in 8 of the runs another program was starting and exiting the whole time (421 to 619 of them per run).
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

share set to 0.3: 40 tests, measured p = 0.333
   held out of 6:   0:2  1:13  2:13  3:9  4:2  5:0  6:1
   binomial says:   0:3.5  1:10.5  2:13.2  3:8.8  4:3.3  5:0.7  6:0.1
   LEAKING seen 1, predicted 0.1 | healthy seen 2, predicted 3.5 | unsure seen 37, predicted 36.4
   fit: pure chance would look this far off or further 2% of the time (DOES NOT match the model)

share set to 0.5: 40 tests, measured p = 0.500
   held out of 6:   0:0  1:2  2:11  3:16  4:7  5:4  6:0
   binomial says:   0:0.6  1:3.8  2:9.4  3:12.5  4:9.4  5:3.8  6:0.6
   LEAKING seen 0, predicted 0.6 | healthy seen 0, predicted 0.6 | unsure seen 40, predicted 38.8
   fit: pure chance would look this far off or further 53% of the time (matches the model)

share set to 0.7: 40 tests, measured p = 0.754
   held out of 6:   0:0  1:0  2:1  3:5  4:13  5:14  6:7
   binomial says:   0:0.0  1:0.2  2:1.2  3:5.1  4:11.7  5:14.4  6:7.4
   LEAKING seen 7, predicted 7.4 | healthy seen 0, predicted 0.0 | unsure seen 33, predicted 32.6
   fit: pure chance would look this far off or further 98% of the time (matches the model)

share set to 0.9: 40 tests, measured p = 0.900
   held out of 6:   0:0  1:0  2:0  3:1  4:4  5:13  6:22
   binomial says:   0:0.0  1:0.0  2:0.0  3:0.6  4:3.9  5:14.2  6:21.3
   LEAKING seen 22, predicted 21.3 | healthy seen 0, predicted 0.0 | unsure seen 18, predicted 18.7
   fit: pure chance would look this far off or further 88% of the time (matches the model)
```

**One row does not fit.** At a share of 0.3, pure chance looks this far off only about 2% of the time. With 4 rows, at least one that odd turns up by luck about 8 times in 100, so it may be luck, or it may be something that this simple model leaves out. This run cannot tell which. It was not run again to get a nicer row.

## What this does not prove

- One real PC and one virtual machine, both Windows 11 (builds 26300 and 26100). Nothing here covers Windows 10.
- GitHub plants every program bug once more on Windows Server 2022 and 2025 at every change. Those runs are not counted above.
- The planted bugs were written by the same hands as the tool. A real leak can be stranger.
- The driver tests only ran in the virtual machine. The one real driver leak this tool came from was found by hand, before the tool existed.
- Rehearsals found and fixed bugs in the tool and in the planted bugs. Only the final, frozen version is counted above.
- The other AI model checked the tool, its setup scripts, `tests/cases.py` and `tests/simulate.py`. It did not check the last version of the planted bugs, the test drivers or `tests/prove.py`.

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
