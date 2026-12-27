# Helping out

**The most useful thing you can send is a real leak.** Run `python zombie_alarm.py`, and if it names a program or a driver, open an issue with what it said. One line saying "this program, this version" helps the next person who searches for it.

**The second most useful thing is a wrong answer.** Say what it said, what the truth was, and how you know.

## Changing the code

1. `python zombie_alarm.py selftest` has to pass.
2. `python tests/prove.py blind --n 1` plants every bug once and scores the answers. About 10 minutes. It has to say 16 of 16.
3. `python tests/cases.py` tries the corner cases that once fooled it, in a few seconds. It has to end with ALL OK.
4. `python tests/simulate.py` tries the naming rule on 66,000 made up PCs. About 25 minutes, or about 8 with `--n 1000`. It has to end with OK.
5. If you fix a wrong answer, plant it: add the case to `tests/cases.py`, or to `tests/bugs.py` and `tests/prove.py`, so it can never come back unseen.
6. The tool stays one file, with no dependencies, no admin rights and nothing that changes the PC. It opens no running program on purpose.
7. It would rather say "I cannot tell" than guess.

`tests/bugs.py` makes Windows keep closed programs on purpose. It all goes away when the planted program ends. While a `watch-*` bug runs it also holds every `cmd.exe` you close yourself.

The drivers in `tests/driver/` break Windows on purpose. They are for a throwaway virtual machine in test mode and nothing else.

## Adding a memory tag

`TAG_MAKERS` in `zombie_alarm.py` turns a kernel memory tag into the Windows routine that makes it. To add one, show how you know: a Microsoft page, or the output of the tool next to a driver that is known to leak it.
