<p align="center">
  <img src="assets/hero.svg" width="100%" alt="zombie-alarm. Your PC gets slower the longer it stays on. This finds the program or driver to blame. Closed programs hang on a rack, each with a claim ticket. The alarm says LEAKING and names the program. When that program closes, the pile is gone.">
</p>

<p align="center">
  <a href="https://github.com/Bigmexican1994/zombie-alarm/actions/workflows/tests.yml"><img src="https://github.com/Bigmexican1994/zombie-alarm/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
</p>

**Does your Windows PC get slower the longer it stays on, and a restart fixes it for a while?** There is one cause that Task Manager never shows you: Windows has stopped throwing closed programs away.

Think of a coat check. Every program that closes hands in its coat. As long as somebody holds a claim ticket for it, Windows has to keep the coat on the rack. Normally that somebody lets go within moments. When a buggy program or driver never lets go, the rack fills with coats nobody will ever collect. Everything that lists programs has to walk past every one, so the whole PC drags more with each hour.

`zombie_alarm.py` is one file. It tells you whether that is happening, and who is doing it. It only reads. No admin rights, no installs, no dependencies.

## Try it

You need 64 bit Windows and [Python](https://www.python.org/downloads/) 3.8 or newer.

```
git clone https://github.com/Bigmexican1994/zombie-alarm
cd zombie-alarm
python zombie_alarm.py
```

On a healthy PC that takes 7 seconds:

```
03:18:40  started 6 tiny programs, let them exit, waited 3 s: 0 still held, 6 thrown away  ->  healthy
03:18:44  started 24 tiny programs, let them exit, waited 3 s: 0 still held, 24 thrown away  ->  healthy
   Healthy. 16 dead programs are on the books right now, which is normal in small numbers.
```

On a PC with a leak it keeps going until it can say who:

<p align="center">
  <img src="assets/demo.svg" width="100%" alt="The same command on a PC with a leak. The text is below.">
</p>

<details>
<summary>The same thing as text</summary>

```
19:13:43  started 6 tiny programs, let them exit, waited 3 s: 6 still held, 0 thrown away  ->  LEAKING
   Making sure, and finding out who (up to two minutes)...

WHO IS HOLDING THEM?
   started 60 tiny programs and let them exit: 60 still held after 2 seconds.
   A PROGRAM is holding them: python.exe [32540] picked up 60 new claims on programs in that time.
   The gentle fix: close or restart that one program. Windows throws the whole pile away
   the moment the holder closes. No reboot needed. If it comes back, that program has the bug.
```

That is real output, with a leak planted on purpose by `tests/bugs.py`.
</details>

## How it works

<p align="center">
  <img src="assets/how-it-works.svg" width="100%" alt="Four steps. 1, start 6 tiny programs that do nothing at all. 2, let them go: they all exit, wait 3 seconds. 3, count: gone is healthy, still here is a leak. 4, name it: whose claims follow the size of each batch?">
</p>

1. **Start 6 tiny programs** that do nothing (`cmd /c exit`, no window).
2. **Let them go.** They all exit. Wait 3 seconds.
3. **Count.** All gone? Then 24 more have to go, too, because some leaks keep only one in four. If all 30 are gone, that is healthy. Anything still on Windows' books gets a closer look.
4. **Name it.** Start batches of 10, 30 and more. Windows says how many claims there are on each dead program, so whoever is holding them must have gained exactly that many, batch after batch. Then wait until the newest ones are 15 seconds old and look again, because some programs are only slow to let go. Unless one program clearly holds everything, whoever fits has to do it again on 80 more.

Most holders grab everything that starts, not only the test programs. So the claims on every other dead program are counted at each look, too. And some innocent programs keep the programs they started themselves. Windows says who started each one, so those claims are set aside.

If there is no handle on them, and Windows' own count of dead threads did not rise with them either, only a driver can be holding them. Then it reads the traces the leak leaves in kernel memory and ranks the drivers that could have left them. [More on that below.](#how-it-names-a-driver-without-a-debugger)

## What it can tell you

| It says | It means | What to do |
|---|---|---|
| healthy | Closed programs are thrown away as they should be | Nothing. Something else is slow |
| a PROGRAM is holding them | It names the program, or the programs if several share the leak | Close or restart it. The pile goes at once, no reboot |
| Each of these programs could be the one | More than one fits, and it cannot tell which. Some of them may be innocent | Close one, check again |
| a HOARDER, most likely | One program sits on its own closed children. The best fit, not proof | Close it and count again |
| a DRIVER is holding them | Closing apps will not help. You get a ranked list of drivers | Update the top one, check again |
| a pile held by somebody | Old closed programs are kept, new ones are not. It lists who could be it | Close one and count again, or restart |
| slow, not a leak | Something looks at each closed program for some seconds and then lets go | Nothing |
| I cannot tell who | The numbers do not point at anybody, or too few programs stayed to be sure | It says how to find out by hand. It never guesses |

## Commands

| Command | What it does | Time |
|---|---|---|
| `python zombie_alarm.py` | The doctor. Goes as deep as it needs to | 7 s healthy, up to two minutes with a leak. Up to four when the first try cannot tell who |
| `... check` | The 3 second test only, with 6 programs. `check -n 40` also finds a leak that keeps only some, and `check -n 200` one that keeps very few. With 30 or more it gives slow ones 15 seconds to let go, and then it is healthy or LEAKING | 3 to 35 s |
| `... count` | How many dead programs there are, what they were, who started them | 1 s |
| `... who` | A program or a driver? Names the program | 7 s to two minutes |
| `... driver` | The kernel memory traces and the ranked list of drivers. On a healthy PC it says to touch nothing | 3 to 50 s |
| `... alarm` | For the scheduled task | 4 s |
| `... selftest` | Fakes a leak with the script itself as the culprit and checks that every step calls it right | 25 s |

Exit codes, for scripts: 0 healthy, 1 leaking or piling up, 2 could not tell, 3 cannot run on this PC. For `count` a pile starts at 1,000. The doctor, `check` and `count` take `--json`, which adds one line: the word `JSON`, a space, and the answer.

## The alarm

```
powershell -ExecutionPolicy Bypass -File install-alarm.ps1
```

That adds a scheduled task for your user, without admin rights, that runs the 3 second test every 15 minutes with no window. It opens one box if:

- some of its closed test programs are still there after 3 seconds and again 8 seconds later, and the closer look finds that they are kept for good. One of six is enough to look closer, or
- 1,000 or more closed programs are kept, in two looks: by the program that started them, or by something it cannot name. The ones that are off limits to a normal user count, too.

Then it stays quiet about that for 12 hours. It skips a run while a full screen game or a presentation is up. Everything else, errors included, only goes to `%LOCALAPPDATA%\zombie-alarm\alarm.log`. See the box with `python zombie_alarm.py alarm --demo 5`.

`uninstall-alarm.ps1` takes the task out again. The log and a small state file stay in that folder until you delete it.

Why an alarm: the fix for a driver leak is often a driver update or a device you switch off, and a Windows update can quietly undo either one. You would find out from a slow PC weeks later.

## Does it really work?

Bugs were planted on purpose, in shuffled order, and the tool had to say what was wrong without being told:

- **379 of 384 blind trials right**, on a real PC and in a virtual machine. With 95% confidence that is at least 97.3%. The other 5 times it said that it cannot tell, and named nobody.
- 19 kinds of planted trouble: leaks by one program, by two at once, by threads, by four broken drivers, and innocent programs of several kinds that must not be blamed.
- It named a program in 268 trials and never an innocent one.
- **16 of 16 driver line-ups** ended on the guilty driver. If the driver leaves a trace of its own that takes one try. If it leaves none, you go down a short list.
- **66,000 made up PCs** with 60 restless innocent programs each, to see if luck can fool it. For any kind of leak it was wrong in at most 0.30%, and an innocent name came up at all, even on a "one of these" list, in at most 0.07%. These PCs are rough on purpose, and there it often says that it cannot tell.

The full numbers, the raw results and what they do **not** show are in [PROOF.md](PROOF.md).

## The case it was built on

A desktop with a Ryzen 9 7950X and every monitor on a separate NVIDIA card. The Ryzen's built in Radeon graphics had nothing plugged into it, but its driver was loaded (`amdkmdag.sys` 31.0.24002.92).

- 73 minutes after a restart: about 400 programs running and **17,273 dead ones still on the books**, about 230 more every minute.
- Listing all programs once took 1.677 ms with the pile and 0.015 ms after a restart.
- No program had a handle on any of them, so tools that hunt for leaked handles found nothing.
- The 3 second test said 8 of 8 held. The Radeon device was disabled in Device Manager. The same test, seconds later: **0 of 8**. It has stayed that way.

Somebody else ran into the same driver and traced it with a kernel debugger, all the way to the missing line of code: [windows-zombie-process-leak](https://github.com/yzx-deepseek/windows-zombie-process-leak). They report that AMD's Adrenalin 26.10.1 fixes it, so **if you have Radeon graphics, update first**. That has not been tried on the PC above.

## How it names a driver without a debugger

1. Every piece of kernel memory carries a 4 letter tag that says who made it, and Windows shows a normal user the count for each tag. The tool starts 150 tiny programs, lets them exit, and looks for tags that grew by a whole number of records for each program that stayed. It does that twice and keeps what repeats.
2. Four of those tags are simply what a dead program costs. A tag whose text sits inside one of Windows' own files belongs to Windows and blames nobody. What is left is the trace.
3. Some of that memory is made by Windows on behalf of a driver, by one known routine. Which routines a driver uses is plain text inside its file. So the tool reads the file of every loaded driver and ranks the ones that are not Microsoft's, use that routine, and are told about program starts or look programs up by their id. Using the routine alone proves nothing. It also looks up which device each driver runs.

A driver that leaves no memory of its own leaves no trace. Then the tool says so, marks nobody, and gives you the list to go down one at a time.

## Is it safe?

- It changes no setting, stops nothing and frees nothing.
- It asks about ids that belong to **no running program**, with the weakest access right there is, one that cannot read or change anything. It opens no running program on purpose, except itself. That matters next to a game's anti cheat. One rare exception: if a program starts in the very moment of the look and gets an old id, that id can be asked once.
- It runs at idle priority.
- It sends nothing anywhere.

It will not rip the dead programs away, and nothing can do that safely for a driver. Only the holder knows how many claims it took. A tool that hands them back for it has to guess, and a wrong guess crashes Windows. What a driver has already piled up goes away with a restart. What a program has piled up goes the moment that program closes.

## Limits

- Tested on **one PC and one virtual machine**, both Windows 11 (builds 26300 and 26100). GitHub also plants every program bug once on Windows Server 2022 and 2025, with Python 3.8 and 3.13, at every change. One wrong answer there fails the check, and so do more than two times "cannot tell", because those machines stall now and then. Windows 10 is untested.
- Windows hides from a normal user which dead program a claim is on. So a holder is found by what it gains during the test. For a pile that is already there and not growing, the answer is a best fit, and it says so.
- The doctor calls a PC healthy when 30 of 30 test programs are thrown away. A leak that keeps 1 in 10 gets past that 1 time in 24, and one that keeps 1 in 20 about 1 time in 5. `check -n 200` finds those, too.
- An innocent program that keeps many programs is told apart when it started them itself. If a helper starts them for it, and that goes on during the test, it can be named next to the guilty one.
- Windows does not show every dead thread. A program that keeps a fixed number of the newest hidden ones looks like a driver, unless several old dead programs go away during the test.
- If several programs each keep a part of what starts, it may name only one of them, above all when together they keep little. Fix that one and run it again.
- Holding a closed program for more than 15 seconds counts as a leak. So a program that is slower than that gets named, too.
- When many other programs start and end every second, it often says that it cannot tell. With that much going on luck could decide, so it names nobody. Try again when the PC is calmer.
- If fewer than a quarter of the test programs stay for good, it says that something leaks but names nobody. With so few, an innocent program can fit by luck.
- A leak that strikes only now and then, say one second out of every four, can get past the test, because all test programs start within a few seconds. What it leaves behind still shows: `count` tells how many there are, and from about 100 kept ones on the doctor reports the pile.
- If a driver keeps everything and a program holds a few of them as well (up to 1 in 10), only the driver is named.
- More than 1,000 programs that all close within a few seconds, on a PC where something is slow to let go, can set off the alarm's box about a pile. Run `count` a minute later.
- `doctor` looks at an old pile only once. A program that takes some seconds to let go of the programs it started, and starts a hundred or more in that time, is called a hoarder then. Run `count` a few times: a number that does not climb is no leak.
- If Windows itself started the programs of an old pile, the doctor and the alarm's box can both call System [4] the likely holder and say "close it". You cannot close that one. Restart the PC.
- In a script, go by the exit code. The JSON alone can look better than it is: `kind` is about new programs only, so `slow` can come with an old pile (then `hoarders` or `pile` shows it, and the exit code is 1), and `none` with `test` at `unsure` means that there was no answer at all (exit code 2).
- "Healthy" means that new programs are thrown away. An old pile only counts from about 100 that somebody holds, or 100 that nobody seems to hold, or 1,000 in all. Below that the doctor says healthy and shows the number. From 100 on, the ones that are off limits get a line of their own.
- An innocent program that takes a handle on the parent of everything that starts, and keeps it for a minute, looks just like a holder. Next to a leak that several programs share, it can be named instead of them. In 200 starts nothing on the test PC did that. If the program that it names makes no sense to you, close it and check again before you blame it.
- Windows' own System process has thousands of handles to programs on a healthy PC. So for an old pile it always could be the holder, and that proves nothing. The tool says so.
- It needs a turn on the processor. With every core flat out for 10 seconds straight, its test programs cannot finish. Then it says "no clear answer" instead of guessing.
- The table that turns a memory tag into a kernel routine has one entry so far (`D2d`). Additions are welcome.
- A driver counts as marked when the 4 letters of the tag stand anywhere in its file. So an innocent one can get the TOP SUSPECT mark by chance, when the letters are part of a longer word.
- "Not Microsoft's" is read from the version text inside the file, not from its signature.
- "Who started them" is matched by id, and ids get reused. It is a hint.
- The planted drivers were written by the same hands as the tool. The one real driver leak was found by hand, before the tool existed.
- The full screen check has not been tried with a game actually running.

## Standing on

- Bruce Dawson, [Zombie Processes are Eating your Memory](https://randomascii.wordpress.com/2018/02/11/zombie-processes-are-eating-your-memory/), and his FindZombieHandles, which names programs that leak handles.
- Raymond Chen, [Why are there all these processes lingering near death](https://devblogs.microsoft.com/oldnewthing/20150918-00/?p=91561).
- [windows-zombie-process-leak](https://github.com/yzx-deepseek/windows-zombie-process-leak), the same AMD bug traced to its line of code.
- [System Informer](https://github.com/winsiderss/systeminformer/discussions/1505), where a zombie with no handles is traced to a faulty driver.
- Microsoft's [PoolMon guide](https://learn.microsoft.com/en-us/windows-hardware/drivers/debugger/using-poolmon-to-find-a-kernel-mode-memory-leak), the by hand version of the memory trace.

## Help out

Did it find a leak on your PC? [Tell me which program or driver](https://github.com/Bigmexican1994/zombie-alarm/issues/new/choose), and the next person can search for it. Did it get something wrong? That is worth even more. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Copyright (c) 2026 [Bigmexican1994](https://github.com/Bigmexican1994). MIT: use it, change it, share it, and keep that copyright line with it. See [LICENSE](LICENSE). Built with Claude Code.
