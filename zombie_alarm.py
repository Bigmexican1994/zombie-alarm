"""zombie-alarm: does Windows still throw closed programs away?

A program that has closed should vanish. If somebody keeps a claim on it, Windows keeps it on
the books: a "zombie". Task Manager does not show zombies, but everything that lists programs
has to step over them, so the PC gets slower the longer it stays on, and a restart "fixes" it.

    python zombie_alarm.py            the doctor: test, and if it leaks, say who is doing it
    python zombie_alarm.py check      the 3 second test only   (exit 0 healthy, 1 LEAKING, 2 unsure)
    python zombie_alarm.py count      how many dead programs Windows is carrying, and whose
    python zombie_alarm.py who        is a PROGRAM holding them, or a DRIVER? names the program
    python zombie_alarm.py driver     names the suspect driver (about 15 seconds)
    python zombie_alarm.py alarm      for the scheduled task: silent unless it leaks twice in a row
    python zombie_alarm.py selftest   fakes a leak with this script as the culprit, to prove the tool

It only reads. No admin, no installs, no dependencies. It asks Windows about ids that are NOT
running programs or running threads, with the weakest access right there is, so it does not
touch a running game or app. 64 bit Windows 10/11, Python 3.8 or newer.

Exit codes: 0 healthy, 1 leaking (or something keeps a pile), 2 could not tell, 3 cannot run here.
"""
import argparse
import collections
import ctypes
import itertools
import json
import os
import re
import struct
import subprocess
import sys
import time
import _winapi
from ctypes import wintypes

if sys.platform != "win32" or struct.calcsize("P") != 8:
    print("zombie-alarm needs 64 bit Python on 64 bit Windows.")
    sys.exit(3)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass                                    # pythonw has no console at all, and that is fine

ntdll = ctypes.WinDLL("ntdll")
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
NtQSI = ntdll.NtQuerySystemInformation
NtQSI.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
NtQSI.restype = ctypes.c_ulong
NtQIP = ntdll.NtQueryInformationProcess
NtQIP.argtypes = [wintypes.HANDLE, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
NtQIP.restype = ctypes.c_ulong
NtQO = ntdll.NtQueryObject
NtQO.argtypes = [wintypes.HANDLE, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
NtQO.restype = ctypes.c_ulong
k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.OpenProcess.restype = wintypes.HANDLE
k32.CloseHandle.argtypes = [wintypes.HANDLE]
k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(ctypes.c_longlong)] * 4
k32.GetTickCount64.restype = ctypes.c_ulonglong
k32.GetCurrentProcess.restype = wintypes.HANDLE
k32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
k32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.OpenThread.restype = wintypes.HANDLE
k32.GetCurrentThreadId.restype = wintypes.DWORD
k32.GetProcessIdOfThread.argtypes = [wintypes.HANDLE]
k32.GetProcessIdOfThread.restype = wintypes.DWORD

LIMITED = 0x1000            # PROCESS_QUERY_LIMITED_INFORMATION, the weakest right a process handle can carry
STILL_ACTIVE = 259
EPOCH = 11644473600         # seconds between 1601 (Windows time) and 1970 (Python time)
CMD = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "cmd.exe")

# Kernel memory tags that grow by one record for ANY dead program that is still held, even when a
# normal program is the holder. Measured with `selftest` on Windows 11 builds 26100 and 26300.
# Other Windows tags come along on some builds (Toke, SeTd, Wnf, Sema...). Those are not listed
# here: the driver hunt recognises them by finding their text inside Windows' own files.
NORMAL_TAGS = {b"Proc", b"PsIn", b"MiP2", b"EtwS"}

# Tags that Windows allocates on a driver's behalf: tag -> (the kernel routine, plain words).
# The driver that calls the routine has to free the result. One that forgets leaves this tag behind.
TAG_MAKERS = {
    b"D2d ": ("IoVolumeDeviceToDosName", "it turns a disk path into a drive letter, and the driver that asks must free the answer"),
}
WATCHES_STARTS = ("PsSetCreateProcessNotifyRoutine", "PsSetLoadImageNotifyRoutine", "ObRegisterCallbacks")
NEEDLES = WATCHES_STARTS + ("PsLookupProcessByProcessId", "IoVolumeDeviceToDosName")


# ----------------------------------------------------------------------------- asking Windows
def _query(cls, size=0x200000):
    while True:
        buf = ctypes.create_string_buffer(size)
        need = ctypes.c_ulong(0)
        st = NtQSI(cls, buf, size, ctypes.byref(need))
        if st == 0:
            return buf
        if st != 0xC0000004 or size > 0x40000000:
            raise OSError("Windows refused system query %d (0x%08X)" % (cls, st))
        size = max(need.value, size) + 0x100000


def live(born=False):
    """Every running program: {id: name}, or {id: birth time} with born=True. No program is opened."""
    buf, out, off = _query(5), {}, 0
    while True:
        nxt = struct.unpack_from("<L", buf, off)[0]
        pid = struct.unpack_from("<Q", buf, off + 80)[0]
        if born:
            out[pid] = struct.unpack_from("<q", buf, off + 32)[0]
        else:
            ln = struct.unpack_from("<H", buf, off + 56)[0]
            ptr = struct.unpack_from("<Q", buf, off + 64)[0]
            out[pid] = ctypes.wstring_at(ptr, ln // 2) if ptr and ln else ("Idle" if pid == 0 else "?")
        if not nxt:
            return out
        off += nxt


def parents():
    """{id: id of the program that started it} for every running program. No program is opened."""
    buf, out, off = _query(5), {}, 0
    while True:
        nxt = struct.unpack_from("<L", buf, off)[0]
        pid, out_of = struct.unpack_from("<QQ", buf, off + 80)
        out[pid] = out_of
        if not nxt:
            return out
        off += nxt


def _times(h):
    c, e, k, u = (ctypes.c_longlong(0) for _ in range(4))
    k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u))
    return c.value, e.value


def _image(h):
    buf = ctypes.create_string_buffer(1200)
    need = ctypes.c_ulong(0)
    if NtQIP(h, 27, buf, 1200, ctypes.byref(need)) != 0:        # 27 = image file name
        return "?"
    ln = struct.unpack_from("<H", buf, 0)[0]
    ptr = struct.unpack_from("<Q", buf, 8)[0]
    s = ctypes.wstring_at(ptr, ln // 2) if ptr and ln else ""
    return s.rsplit("\\", 1)[-1] or "?"


def _parent(h):
    buf = ctypes.create_string_buffer(48)
    need = ctypes.c_ulong(0)
    if NtQIP(h, 0, buf, 48, ctypes.byref(need)) != 0:           # 0 = basic information
        return -1
    return struct.unpack_from("<Q", buf, 40)[0]


def _handles(h):
    """How many handles point at the object behind h, this one included. 1 = nobody else holds it."""
    buf = ctypes.create_string_buffer(56)
    need = ctypes.c_ulong(0)
    if NtQO(h, 0, buf, 56, ctypes.byref(need)) != 0:
        return None
    return struct.unpack_from("<L", buf, 8)[0]


# ----------------------------------------------------------------------------- the 3 second test
def _let_go(h):
    _winapi.CloseHandle(h)


def _spawn(n, keep=None):
    """Start n tiny hidden programs and let each one exit. Returns [(id, birth time)],
    only for the ones that really did exit: a program that is still running proves nothing.
    keep=None: give up every claim on them (the real test).
    keep=[]:   hang on to them on purpose, which makes THIS script the leak (selftest)."""
    kids = []
    for _ in range(n):
        # /d: skip the user's own cmd startup commands (AutoRun). They are none of our business.
        hp, ht, pid, _tid = _winapi.CreateProcess(CMD, "cmd /d /c exit", None, None, False, 0x08000000, None, None, None)
        _winapi.CloseHandle(ht)                         # the thread is never kept
        if _winapi.WaitForSingleObject(hp, 10000) != 0:
            # Ten seconds to do nothing: something is in the way. End our own child and stop here.
            try:
                _winapi.TerminateProcess(hp, 1)
                _winapi.WaitForSingleObject(hp, 2000)
            except OSError:
                pass
            _winapi.CloseHandle(hp)
            break
        kids.append((pid, _times(hp)[0]))          # we still hold it, so the id cannot have been reused
        if keep is None:
            _winapi.CloseHandle(hp)
        else:
            keep.append(hp)
    return kids


def _held(kids):
    """Which of those are still on Windows' books: ([(id, handles on it)], how many Windows would not
    say). The birth time has to match, so an id that was handed to a new program is never mistaken
    for the old one, and an id that a running program has by now is not even asked.
    "Not for you" is not the same answer as "no such program"."""
    out, refused, new = [], [], live(born=True) if kids else {}
    for pid, born in kids:
        if new.get(pid, born) != born:
            continue
        h = k32.OpenProcess(LIMITED, False, pid)
        if h:
            now, n = _times(h)[0], _handles(h)
            if not now or not born or now == born and n is None:
                refused.append((pid, born))             # it is there, and Windows will not say since when, or how many hold it. So nobody knows
            elif now == born:
                out.append((pid, n))
            k32.CloseHandle(h)
        elif ctypes.get_last_error() != 87:             # 87 = no such program: it is gone, as it should be
            refused.append((pid, born))
    if refused:                                         # unless the id already belongs to somebody new
        now = live(born=True)
        refused = [p for p, born in refused if now.get(p, born) == born]
    return out, len(refused)


def live_threads():
    """The id of every running thread. No thread is opened."""
    buf, out, off = _query(5), set(), 0
    while True:
        nxt, n = struct.unpack_from("<LL", buf, off)
        for i in range(n):
            out.add(struct.unpack_from("<Q", buf, off + 256 + i * 80 + 48)[0])
        if not nxt:
            return out
        off += nxt


REACH = 0x40000             # how far past the last thing it found the search below goes on


def _books(look=None):
    """Ask about every id that no running program and no running thread has. What still answers is dead,
    and somebody keeps it. The list of ids has no end mark, so the search only stops after a long
    stretch with nothing in it. look(handle, id) is called for each dead PROGRAM.
    Returns ({program id: [dead threads of it that are kept, claims on those, or None when Windows would not say]}, ids that are off limits)."""
    programs, threads = live(), live_threads()          # programs and threads get their ids from one list
    kept, denied, i, end = {}, [], 8, max(max(programs), max(threads)) + REACH
    while i < end:
        if i not in programs and i not in threads:
            found = True
            h = k32.OpenThread(0x0800, False, i)        # THREAD_QUERY_LIMITED_INFORMATION
            if h:                                       # a dead THREAD that somebody keeps holds its program too
                row = kept.setdefault(k32.GetProcessIdOfThread(h), [0, 0])
                row[0] += 1
                n = _handles(h)
                row[1] = None if n is None or row[1] is None else row[1] + max(0, n - 1)       # None: Windows would not say
                k32.CloseHandle(h)
            elif look:
                h = k32.OpenProcess(LIMITED, False, i)
                if h:
                    look(h, i)
                    k32.CloseHandle(h)
                elif ctypes.get_last_error() == 5:
                    denied.append(i)
                else:
                    found = False
            else:
                found = False
            if found:
                end = max(end, i + REACH)
        i += 4
    return kept, denied


def kept_threads(pids, rest=None):
    """{program id: [threads still on the books, claims on those threads]} for these dead programs.
    ALL their threads count, not only the first: one kept side thread is enough to keep a program.
    rest: a list that gets every OTHER dead program on this PC, as (when it was born, claims on it, claims on
    its threads, who started it), or (None, 0, 0, 0) for one that is off limits.
    Raises OSError when Windows will not say how many claims there are on one of these. That is not the same as none."""
    others = {}

    def look(h, pid):
        born, died = _times(h)
        if died and pid not in pids:
            others[pid] = (born / 1e7 - EPOCH, _handles(h), _parent(h))
    kept, denied = _books(look if rest is not None else None)
    if any(row[1] is None for p, row in kept.items() if p in pids):
        raise OSError("Windows would not say how many claims there are on a thread")
    if rest is not None:
        for p, (born, n, up) in others.items():
            t = kept[p][1] if p in kept else 0
            rest.append((None, 0, 0, 0) if n is None or t is None else (born, max(0, n - 1), t, up))
        rest += [(None, 0, 0, 0)] * len(denied)
    return {p: row for p, row in kept.items() if p in pids}


NOT_SAID = "Windows would not say what became of %d of them"


def leak_test(n=6, wait=3.0, keep=None):
    """Returns (verdict, still held, the test programs, why it is unsure)."""
    kids = _spawn(n, keep)
    time.sleep(wait)
    held, refused = _held(kids)
    if len(kids) < n:
        return "unsure", held, kids, "a test program was started and did not finish. Something is holding programs up"
    if refused:
        return "unsure", held, kids, NOT_SAID % refused
    if held and len(held) < n:
        return "unsure", held, kids, "some stayed and some went"
    return ("LEAKING" if held else "healthy"), held, kids, ""


MANY = 30                   # so many have to be gone before anybody says healthy


def sure_test(n, wait):
    """The same test for the doctor. Six that are all gone prove little when somebody keeps only some: with 1 in 4 kept,
    six get away 1 time in 6. Thirty get away 1 time in 5,000. So when all are gone, the rest of the thirty follow."""
    word, held, kids, why = leak_test(n, wait)
    say_test(word, held, kids, n, wait, why)
    if word == "healthy" and n < MANY:
        word, held, more, why = leak_test(MANY - n, wait)
        say_test(word, held, more, MANY - n, wait, why)
        kids += more
    return word, held, kids, why


def say_test(word, held, kids, n, wait, why):
    unknown = next((r for r in range(1, len(kids) + 1) if why == NOT_SAID % r), 0)
    print("%s  started %d tiny programs, let them exit, waited %.0f s: %d still held, %d thrown away%s  ->  %s%s" % (
        time.strftime("%H:%M:%S"), n, wait, len(held), max(0, len(kids) - len(held) - unknown), ", %d not known" % unknown if unknown else "", word, (" (%s)" % why) if why else ""))


# ----------------------------------------------------------------------------- the pile
def dead_pile():
    """Every id that is not a running program gets asked "are you a program?". Windows answers
    "no such thing" (free), "yes, but not for you" (dead and held, off limits), or hands over a look."""
    dead = []

    def look(h, pid):
        code = wintypes.DWORD(0)
        k32.GetExitCodeProcess(h, ctypes.byref(code))
        born, died = _times(h)
        dead.append({"pid": pid, "name": _image(h), "parent": _parent(h), "code": code.value, "born": born,
                     "died": (died / 1e7 - EPOCH) if died else 0, "handles": _handles(h)})
    kept, denied = _books(look)
    b = live()
    # 259 means "still running", but a program may also END with that number. A time of death settles it.
    dead = [d for d in dead if d["pid"] not in b and (d["died"] or d["code"] != STILL_ACTIVE)]
    dim = {d["pid"] for d in dead if d["handles"] is None or kept.get(d["pid"], (0, 0))[1] is None}         # Windows would not say how many claims there are
    dead, denied = [d for d in dead if d["pid"] not in dim], [p for p in denied if p not in b] + sorted(dim)
    # A program that closed a few seconds ago is still being cleaned up. That is not a zombie yet.
    t = time.time()
    settled = [d for d in dead if not (d["died"] and t - d["died"] < 5)]
    for d in settled:
        d["held_by"] = "program" if d["handles"] != 1 else ("thread" if kept.get(d["pid"], (0, 0))[1] else "loose")
    return settled, denied, b, len(dead) - len(settled)


PILE = 1000                         # count and the scheduled alarm
COMBINED = 180                      # doctor and who: two groups of 90, with room for normal background activity


def cmd_count(as_json=False):
    dead, denied, now, fresh = dead_pile()
    if as_json:
        print("JSON " + json.dumps({"dead": len(dead), "off_limits": len(denied), "fresh": fresh, "running": len(now)}))
    print("%s  up %.1f h | %d programs running | %d dead ones still on the books (+%d that closed in the last 5 s, +%d system ones off limits to a normal user)" % (
        time.strftime("%H:%M:%S"), k32.GetTickCount64() / 3600000.0, len(now), len(dead), fresh, len(denied)))
    if dead:
        names = collections.Counter(d["name"] for d in dead)
        parents = collections.Counter((now.get(d["parent"], "(parent gone)"), d["parent"] if d["parent"] in now else 0) for d in dead)
        ages = sorted((time.time() - d["died"]) / 60 for d in dead if d["died"])
        bare = sum(1 for d in dead if d["held_by"] == "loose")
        print("   what they were:    " + ", ".join("%s x%d" % kv for kv in names.most_common(8)))
        print("   who started them:  " + ", ".join("%s [%s] x%d" % (n, p or "-", c) for (n, p), c in parents.most_common(6))
              + "   (matched by id, and ids get reused: a hint, not proof)")
        print("   a handle holds:    %d        no handle on it or on its threads (Windows or a driver; a few is normal): %d" % (len(dead) - bare, bare))
        if ages:
            print("   how long dead:     newest %.1f min, middle %.1f min, oldest %.1f min" % (ages[0], ages[len(ages) // 2], ages[-1]))
    print("   A few dozen is normal (a parent still reading its child's result). Thousands, or a number that")
    print("   only ever climbs, is a leak. The sure test:  python zombie_alarm.py")
    return 1 if len(dead) + len(denied) >= PILE else 0


# ----------------------------------------------------------------------------- program or driver?
def parent_handles():
    """Handles pointing at this script, the running parent of every test program."""
    return _handles(k32.GetCurrentProcess())


def claims_by_owner():
    """Three tables from the system handle list: {program id: handles it holds to PROCESS objects},
    {program id: handles it holds to THREAD objects}, and the two added up. A dead program stays on the books while
    anyone holds a handle to it OR to one of its threads, so both count as a claim.
    Opens a handle to nothing but this script and its own thread (to learn the two type numbers)."""
    me = os.getpid()
    mine_p = k32.OpenProcess(LIMITED, False, me)
    mine_t = k32.OpenThread(0x0800, False, k32.GetCurrentThreadId())
    try:
        buf = _query(64, 0x400000)
        n = struct.unpack_from("<Q", buf, 0)[0]
        ptype = ttype = None
        count = collections.Counter()
        # entry, 40 bytes: object 8, owner id 8, handle value 8, access 4, backtrace 2, type 2, attributes 4, reserved 4
        for _obj, pid, hv, _acc, _bt, ti, _at, _rs in struct.iter_unpack("<QQQLHHLL", memoryview(buf)[16:16 + n * 40]):
            if pid == me:
                if hv == mine_p:
                    ptype = ti
                elif hv == mine_t:
                    ttype = ti
            count[(pid, ti)] += 1
    finally:
        k32.CloseHandle(mine_p)
        k32.CloseHandle(mine_t)
    if ptype is None or ttype is None:
        raise OSError("could not find this script's own handles in the system list")
    procs, threads = {}, {}
    for (pid, ti), c in count.items():
        if ti == ptype:
            procs[pid] = c
        elif ti == ttype:
            threads[pid] = c
    both = collections.Counter(procs)
    both.update(threads)
    return procs, threads, both


BATCHES = (10, 30, 20, 40, 15)      # test programs per batch. Different sizes on purpose, see _suspects()
SETTLE = 15.0                       # seconds a holder gets to let go before it counts as a leak
AGAIN = 80                          # test programs for the check that a suspect does it again
CALM = 20.0                         # seconds to wait before the second try, when the first one could not name anybody
ENOUGH = 0.25                       # fewer than this share left? Then luck can fool the naming, so nobody is named
HALF = 0.5                          # a slow one that lets go of everything is only named when it had at least this share
TABLE = {"process": 0, "thread": 1, "both": 2}      # which of the three claims_by_owner() tables tells


def _hangs_on(held, kept):
    """What do these dead programs hang on? Looked at, not guessed from who gained handles."""
    n = float(len(held))
    if not held:
        return ""
    if any(hc is None for _, hc in held):
        return "mixed"
    by_handle = sum(1 for _, hc in held if hc > 1)
    by_thread = sum(1 for p, hc in held if hc == 1 and p in kept and kept[p][1])       # a dead thread that nobody has a handle on proves no program
    bare = n - by_handle - by_thread                    # no handle on it and none on any of its threads
    if bare > 0.1 * n:
        return "reference" if bare >= 0.9 * n else "mixed"
    if sum(1 for p, hc in held if hc > 1 and p in kept and kept[p][1]) >= 0.1 * n:
        return "both"                                   # one may hold the programs, and another one their threads
    return "process" if by_handle >= 0.9 * n else "thread" if by_thread >= 0.9 * n else "both"


def _on(held, kept):
    """How many claims there really are on these dead programs: [on them, on their threads, both]."""
    a, b = sum(max(0, (hc or 1) - 1) for _, hc in held), sum(kept[p][1] for p, _ in held if p in kept)
    return [a, b, a + b]


GRIP = 8                            # a program can have up to so many handles on each program that it started itself


def _own_aside(looks, i):
    """Some programs keep the programs that they started themselves. That has nothing to do with ours, and every dead
    program says who started it. So whoever has gained a claim for each one of its own, look after look, gets those
    taken off its count, and they are taken off the count of all the other dead programs, too. Some keep several
    on each, or not the same number on every one. How many there are on each is known, but not whose they are. So
    these are tried: so many on each (or all there are), and all but one or two that somebody else has. What fits best counts.
    "spare" says how many MORE of its claims can be on its own. Returns copies of the looks, for table i."""
    ways = [lambda n, k=k: min(k, n) for k in range(1, GRIP + 1)] + [lambda n, k=k: max(0, min(n, GRIP) - k) for k in (1, 2)]

    def has(x, p, way):
        """[On its dead ones, on the newest of those, and on all of its own. The running ones have as many as the dead ones]"""
        mine = x["own"].get(p, {"dead": [], "running": 0})
        each = [(sum(way(n) for n in ((row[i],) if i < 2 else row[:2])), row[2]) for row in mine["dead"]]
        dead = sum(n for n, _ in each)
        return [dead, sum(n for n, new in each if new), dead + (0 if i == 1 else mine["running"] * (dead / float(len(each)) if each else way(1)))]
    out = [dict(x, claims=[dict(t) for t in x["claims"]], rest=[list(r) for r in x["rest"]], young=list(x["young"]), spare={}) for x in looks]
    for p in {p for x in looks for p in x["own"]}:
        fits, most = [], [has(x, p, ways[GRIP - 1]) for x in looks]
        for k, way in enumerate(ways):
            all_ = [has(x, p, way) for x in looks]
            gains = [(x["claims"][i].get(p, 0) - looks[0]["claims"][i].get(p, 0), y[2] - all_[0][2]) for x, y in zip(looks[1:], all_[1:])]
            if any(n >= 3 for _, n in gains) and all(got >= 0.9 * n - 2 for got, n in gains):
                fits.append((sum(abs(got - n) for got, n in gains), k, all_))
        best = min(fits, key=lambda f: f[:2])[2] if fits else [[0, 0, 0]] * len(looks)
        for x, new, mine, top in zip(looks, out, best, most):
            new["spare"][p] = top[0] - mine[0] + (x["own"].get(p, {"running": 0})["running"] if i != 1 else 0) * (1 if fits else GRIP)
            if fits:
                new["claims"][i][p] = x["claims"][i].get(p, 0) - mine[2]
                new["rest"] = [[n - (j == i) * mine[0] for j, n in enumerate(r)] for r in new["rest"]]
                new["young"][i] -= mine[1]
    return out


def _suspects(looks, how, was_running, cleared=()):
    """Who gained the claims that are really there, batch after batch? One program, or two or three together.
    looks: what was seen before the test and after each batch, see look() in diagnose().

    The claims on ALL test programs are counted every time, so what the holder must have gained since the
    last look is known: that count now, minus that count then. (Minus, because a holder may let go of
    earlier ones meanwhile.) Most holders grab every program that starts, not only ours. So the claims on
    every other dead program of this PC are counted, too, and a holder has to fit one of the two: ours alone, or all.
    The batches differ in size on purpose: an unrelated program that happens to open handles at the same
    moment does not follow the sizes. A program that only just started brings handles to its own threads
    with it, so it had to be running before the test.
    The more programs in a group, the easier it adds up by luck. So two need three looks (and a
    fourth to settle it), three need five and a closer fit, and only a single program may be off once. Those rules come from tests/simulate.py.
    cleared: groups that fitted before and then turned out not to hold what is left. Not those again.
    Returns every smallest group that adds up, as [{program id: its share}]. One is an answer. More than
    one is not: then only more batches can tell."""
    i, limits, due = TABLE[how], [], [0.0, 0.0]
    looks = _own_aside(looks, i)
    for old, new in zip(looks, looks[1:]):
        limits.append([_limits(old, new, i, how, share) for share in (0.1, 0.1, 0.05)])
        due = [due[0] + new["fresh"][i], due[1] + new["fresh"][i] + max(0, new["rest"][1][i] - old["rest"][1][i])]
    gain = {}
    for p in {p for x in looks for p in x["claims"][i]}:
        if p in was_running:
            g = [new["claims"][i].get(p, 0) - old["claims"][i].get(p, 0) for old, new in zip(looks, looks[1:])]
            if sum(abs(x) for x in g) >= 0.1 * due[0]:  # under a tenth is not told apart from noise
                gain[p] = g
    gain = dict(sorted(gain.items(), key=lambda kv: -sum(abs(x) for x in kv[1]))[:20])
    fits = []
    for size in [n for n in (1, 2, 3) if len(limits) >= (1, 3, 5)[n - 1]]:
        for them in itertools.combinations(gain, size):
            if frozenset(them) in cleared or any(set(f) <= set(them) for f, _ in fits):    # a smaller group already explains it all
                continue
            got = [sum(gain[p][b] for p in them) for b in range(len(limits))]
            for k in (0, 1):                            # 0: it only has ours. 1: it has every new one
                read = [(x, limits[b][size - 1][k]) for b, x in enumerate(got) if limits[b][size - 1][k]]       # too noisy to read: no evidence, for or against
                if len(read) >= min(len(limits), size + 2) and sum(1 for x, y in read if not _in(x, y)) <= (1 if size == 1 and len(read) > 3 else 0):
                    fits.append((them, due[k] or 1.0))
                    break
    return [{p: sum(max(0, x) for x in gain[p]) / total for p in them} for them, total in fits]


def _again(calm, old, new, i, how, good, slow):
    """Luck can make an innocent program fit once. Here every group had to do it a second time, on a new and
    bigger batch: together they explain it all again. And only those are named who reacted to OUR programs. Between
    calm and old none of ours was started. Whoever picked up claims at the same pace then has nothing to do with
    ours. A program that opens six handles every time falls out here, too.
    When luck could have made the difference, the whole group is out: then nobody can tell. The same when it can have
    been its own programs, or some that are off limits.
    slow: somebody lets go late. Then the newest ones that are not ours may be his."""
    fresh, out = new["fresh"][i], {}
    limits = _limits(old, new, i, how, slow=slow)
    pace = (new["at"] - old["at"]) / max(1.0, old["at"] - calm["at"])
    moved = lambda p, a, b: b["claims"][i].get(p, 0) - a["claims"][i].get(p, 0)
    other = lambda p: max(0, new["spare"].get(p, 0) - old["spare"].get(p, 0)) + max(0, new["off"] - old["off"])
    for has in good:
        total, stay, react = float(sum(n for n, _, _ in has)), [], {}
        if not any(_in(sum(moved(p, old, new) for _, p, _ in has), x) for x in limits):
            continue
        for n, p, name in has:
            more, usual, share = moved(p, old, new), pace * max(0, moved(p, calm, old)), n / total * fresh
            stir = pace * abs(moved(p, calm, old))       # whoever lets go of a lot is a restless one, too
            luck = 2 * (max(0, more) + stir) ** 0.5 if stir else 0
            if more - usual >= max(3, 0.15 * fresh, 0.5 * share, luck):
                stay.append((n + more, p, name))
                react[p] = more - usual, (more + stir) ** 0.5 if stir else 0, other(p)
            elif stir and share - (more - usual) < luck:
                break                                   # it may have, and it may not have
        else:
            # One of them may only have had a lucky moment, and the others explain all of ours without it? Then nobody can tell
            if any(m < 3.5 * luck + 1.2 * spare and sum(x[0] for q, x in react.items() if q != p) >= 0.9 * fresh for p, (m, luck, spare) in react.items()):
                continue
            if len(stay) < len(has):
                # The full group fitted. After dropping somebody the rest must still fit on its own.
                gained = sum(moved(p, old, new) for p in react)
                if sum(x[0] for x in react.values()) < fresh or not any(_in(gained, x) for x in limits):
                    continue
            if stay:
                out[tuple(sorted(p for _, p, _ in stay))] = sorted(stay, reverse=True)
    return list(out.values()) if fresh >= 0.1 * new["new"] else []


def _in(x, limits, more=(0, 0)):
    return limits is not None and limits[0] - more[0] <= x <= limits[1] + more[1]


def _limits(old, new, i, how, share=0.1, slow=False):
    """Between how many and how many claims must the holder have gained from one look to the next?
    Two answers: (when it only has ours, when it has every new program on this PC). None: too uncertain to tell anything.
    slow: somebody else lets go late, so some of the newest ones are his."""
    low, high = new["least"][i] - old["most"][i], new["most"][i] - old["least"][i]
    ours = share * max(new["fresh"][i], abs(low), abs(high)) + 2
    low2, high2 = low + new["rest"][0][i] - old["rest"][1][i], high + new["rest"][1][i] - old["rest"][0][i]
    every = share * max(new["fresh"][i], abs(low2), abs(high2)) + 2
    # Nobody may look at claims on a program that is still running, so expect as many on each as there are on ours,
    # give or take what luck does to that. One that is off limits can have any number
    each = max(x["all"][i] / max(1, x["there"]) for x in (old, new))
    expect, luck = each * (new["running"] - old["running"]), max(1.0, each) * (new["running"] + old["running"]) ** 0.5
    more, less = max(0, new["off"] - old["off"]) * max(1.0, each), max(0, old["off"] - new["off"]) * max(1.0, each)
    if slow:
        his = new["young"][i] - old["young"][i]
        more, less, luck = more + max(0, -his), less + max(0, his), luck + (new["young"][i] + old["young"][i]) ** 0.5
    wide = luck + max(more, less) > max(8, 0.5 * new["fresh"][i])
    return (low - ours, high + ours), None if wide else (low2 + expect - every - luck - less, high2 + expect + every + luck + more)


def thread_objects():
    """How many threads exist, running and dead: Windows' own count, exact to a few. None if it will not say.
    So dead threads that nobody may look at still show up as a number. Opens nothing."""
    size = 0x8000
    while True:
        buf, need = ctypes.create_string_buffer(size), ctypes.c_ulong(0)
        if NtQO(None, 3, buf, size, ctypes.byref(need)) == 0:           # 3 = every type of object, with its count
            break
        size *= 2
        if size > 0x800000:
            return None
    n, off, base = struct.unpack_from("<L", buf, 0)[0], 8, ctypes.addressof(buf)
    for _ in range(n):
        ln, room = struct.unpack_from("<HH", buf, off)
        ptr = struct.unpack_from("<Q", buf, off + 8)[0]
        if ctypes.wstring_at(ptr, ln // 2) == "Thread":
            return struct.unpack_from("<L", buf, off + 16)[0]
        off = (ptr - base + room + 7) & ~7
    return None


def _unseen(looks, left):
    """Do dead threads that Windows will not show come and go together with the kept programs, ours and others? Then a program may
    be holding those threads, and no driver can be blamed. Compared from look to look, because a holder may be
    letting go of earlier ones while it picks up new ones, and then the total stands still. And once over the whole
    time against the ones that are left, because somebody else may have held the others and let go of them. (If old
    ones of other programs went away meanwhile, their threads went with them.)
    Returns how many came along for each kept program: near 0 for a driver, near 1 for a holder. None: not known."""
    if any(x["unseen"] is None for x in looks):
        return None
    old = [x["loose"] + x["off"] for x in looks]
    said = [(looks[-1]["unseen"] - looks[0]["unseen"] + max(0, old[0] - old[-1])) / float(left)] if left else []
    # Somebody who keeps the newest 1,000 threads lets go of an old one for each new one, so the total stands still. Then there are at least
    # as many as we started, and old programs go away. (Those that were there at the first two looks. With a driver leak nothing goes away.)
    gone = len((looks[0]["old"] & looks[min(1, len(looks) - 1)]["old"]) - looks[-1]["old"]) + max(0, looks[0]["off"] - looks[-1]["off"])
    if gone >= 3 and min(x["unseen"] for x in looks) >= 0.5 * left:
        said.append(0.5)
    for off in (0, 1):                                  # those that are off limits may be kept by somebody else. So once without them
        dead = [x["there"] + x["loose"] + off * x["off"] for x in looks]
        moves = [(dead[k + 1] - dead[k], looks[k + 1]["unseen"] - looks[k]["unseen"]) for k in range(len(looks) - 1)]
        size = sum(abs(n) for n, _ in moves)
        if size >= 10:
            shaky = sum(abs(t) for _, t in moves) > 0.5 * size          # too many come and go to tell
            said.append(max(0.5 * shaky, sum(t if n > 0 else -t for n, t in moves if n) / float(size)))
        big = [t / float(n) for n, t in moves if n >= 20]              # it can let go of many old ones at one moment. The other batches show it
        if big and 2 * sum(1 for x in big if x >= 0.6) >= len(big):
            said.append(0.5)
    return max(said) if said else None


def diagnose(keep=None, earlier=(), again=True, parent_start=-1):
    """Start tiny programs in batches, let them exit, and look at what is left holding them.
    kind: none     nothing is held
          slow     held for some seconds and then let go: not a leak
          program  one or more programs, named in holders
          driver   a driver
          unclear  something holds them and this tool cannot say who. It never guesses
          unsure   the test itself could not be finished: why says what went wrong
    how:  process (handles to the programs), thread (handles to their threads), both,
          reference (no handle anywhere: only a driver can do that),
          handle (a driver's handles, which live in the System process).
    earlier: the programs of the 3 second test just before. The holder has those too.
    parent_start: handles on this script before the first test. -1 for no earlier reading, None if Windows hid it.
    again: when nobody can be named, because too much is going on for example, wait a little and look one more time."""
    res = {"started": 0, "held": 0, "left": 0, "kind": "none", "how": "", "holders": [], "kids": [], "blind": False, "shared": False, "few": False, "why": ""}
    was_running, t_start = set(live()), time.time()
    kids, held, looks, fits, how, blind = res["kids"], [], [], [], "", False
    todo, cleared, t_last, checks = list(BATCHES), set(), 0.0, 2

    def unsure(why):
        res.update(kind="unsure", why=why, holders=[])
        return res

    def watched(holders, late=False):
        """Could one of these only be watching us? A monitor that takes a handle on the running parent of every new
        program gains one on this script each time, and in the counts that looks like holding the programs. So nobody
        is named when the new handles on this script can explain half of what they gained or more. A monitor watches
        other new programs, too, so never more than what is held of ours counts as gained. The last look decides: by
        then a monitor that lets go within SETTLE has done so. late: they let go, so go by every look."""
        if how not in ("process", "both") or not holders:
            return False
        i, a = TABLE[how], looks[0]
        for b in looks[1:] if late else looks[-1:]:
            rise = b["rise"]
            if rise is None:
                return True
            if rise > 2:
                for n, p, _ in holders:
                    gain = b["claims"][i].get(p, 0) - a["claims"][i].get(p, 0)
                    if 2 * rise >= min(b["mine"][i], gain, n or gain):      # n leaves out its own children, and is 0 for a slow one
                        return True
            if not late and b["new"] == AGAIN:
                # The extra batch has to stand on its own. Do not count the earlier rise twice.
                more = max(b["parent"]) - looks[-2]["parent"][-1]
                if more > 2:
                    old, new = _own_aside(looks, i)[-2:]
                    for _, p, _ in holders:
                        gain = new["claims"][i].get(p, 0) - old["claims"][i].get(p, 0)
                        if 2 * more >= min(new["fresh"][i], gain):
                            return True
        return False

    def let_go_of(kind, holders=()):
        """The programs of this closer look are gone. Are those of the test before it gone, too?"""
        res.update(kind=kind, holders=[] if watched(holders, late=True) else list(holders))
        while True:
            first, refused = _held(earlier)
            first = len(first)
            if refused:
                return unsure("Windows would not say what became of %d of the first test programs" % refused)
            if not first:
                return res
            if time.time() - t_start >= SETTLE * (1 if first > 2 else 2):       # one or two: give those more time
                res.update(kind="unclear", how="", few=True, left=first, holders=[], why="%d of the first %d test programs %s still held, and all the newer ones were let go. So it comes and goes" % (
                    first, len(earlier), "is" if first == 1 else "are"))
                return res
            time.sleep(1.0)

    def few(left):
        """Did so few of them stay that an innocent program can fit by luck? Then nobody is named."""
        if left >= ENOUGH * len(kids):
            return False
        res.update(kind="unclear", few=True, holders=[], why="only %d of %d stayed. That is a leak, but too few to tell a holder from somebody who opened a few handles by chance" % (left, len(kids)))
        return True

    def quiet(fresh):
        """Did hardly any other program come or go since the first look? Then luck had little to work with."""
        i = TABLE.get(how, 0)
        return sum(abs(new["rest"][1][i] - old["rest"][1][i]) + new["running"] + abs(new["off"] - old["off"]) for old, new in zip(looks, looks[1:])) <= 0.1 * fresh + 2

    def look(batch):
        """Count everything once: who has how many claims, how many there really are on every test program so
        far, on the new ones and on those of this closer look, and how many other programs came along."""
        nonlocal blind
        dim, new, ours, every, tables = False, {k[0] for k in batch}, {k[0] for k in kids}, {k[0] for k in list(earlier) + kids}, None

        def count():
            nonlocal blind, dim
            now, _refused = _held(list(earlier) + kids)
            rest = []
            try:
                return now, kept_threads(every, rest), rest
            except OSError:                             # then nobody can say that no program has a claim on them
                blind = dim = True
                return now, {}, []

        def sums(rows):
            a, b = sum(r[1] for r in rows), sum(r[2] for r in rows)
            return [a, b, a + b]
        early = count()
        before = parent_handles()
        try:
            tables = claims_by_owner()
        except OSError:
            blind = True
        # A monitor can let go while Windows lists the handles, or during the next count of dead threads.
        parent = before, parent_handles()
        # Other handles on us can close. Keep the lowest count for later looks and the retry.
        # A later drop must not change the rise we already saw.
        if looks:
            base = looks[-1]["base"]
        else:
            counts = parent if parent_start == -1 else parent + (parent_start,)
            base = None if None in counts else min(counts)
        rise = None if base is None or None in parent else max(parent) - min(base, before)
        if base is not None:
            base = min(n for n in (base,) + parent if n is not None)
        births = {p: born / 1e7 - EPOCH for p, born in live(born=True).items()}
        young, up, own = [p for p, born in births.items() if born > t_start - 60 and p not in every], parents(), {}         # and only the young ones: they end soon
        now, kept, rest = count()                       # somebody may be letting go this very moment: count twice
        since = time.time() - (SETTLE + 1)              # use one cutoff for the claims we count and the ones we set aside
        # who started those others? For each one: its dead ones (claims on it, on its threads, is it one of the newest) and how many still run
        for p in young:
            if up.get(p) in births:
                own.setdefault(up[p], {"dead": [], "running": 0})["running"] += 1
        for born, n, t, p in rest:
            if born is not None and births.get(p, born + 1) <= born:            # ids get reused: it has to be older than its child
                own.setdefault(p, {"dead": [], "running": 0})["dead"].append((n, t, born > since))
        least, most = ([f(x) for x in zip(_on(*early[:2]), _on(now, kept))] for f in (min, max))
        fresh, mine = [(p, hc) for p, hc in now if p in new], [(p, hc) for p, hc in now if p in ours]
        total = None if dim else thread_objects()       # threads that are dead and kept, less the ones seen on the test programs
        unseen = None if total is None else total - len(live_threads()) - sum(row[0] for row in kept.values())
        looks.append({"at": time.time(), "claims": tables, "unseen": unseen, "new": len(batch), "least": least, "most": most, "all": _on(now, kept), "there": len(now), "fresh": _on(fresh, kept),
                      "parent": parent, "base": base, "rise": rise, "mine": _on(mine, kept), "running": len(young),
                      "own": own, "off": sum(1 for r in rest if r[0] is None),
                      "rest": [[f(x) for x in zip(sums(early[2]), sums(rest))] for f in (min, max)],        # the claims on dead programs that are not ours
                      "young": sums([r for r in rest if r[0] is not None and r[0] > since]),
                      "loose": sum(1 for r in rest if r[0] is not None and not r[1] and not r[2]), "old": {r[0] for r in rest if r[0] is not None}})
        return _hangs_on(mine, kept)

    def once_more(good, slow):
        """One more batch, bigger than the others, and all the time to let go of it. Who fits AGAIN?"""
        batch = _spawn(AGAIN, keep)
        ended = time.time()
        kids.extend(batch)
        if len(batch) < AGAIN:
            return "a test program was started and did not finish. Something is holding programs up", []
        first = None
        while True:
            time.sleep(2.0 if first is None else 1.0)
            still, refused = _held(batch)
            if first is None:
                first = len(still)
                held.extend(still)
            if refused:
                return "Windows would not say what became of %d test programs" % refused, []
            if not still or time.time() - ended >= SETTLE:
                break
        now, refused = _held(kids)
        if refused:
            return "Windows would not say what became of %d test programs" % refused, []
        res.update(started=len(kids), held=res["held"] + first, left=len(now))
        look(batch)
        return "", [] if blind else _again(*_own_aside(looks, TABLE[how])[-3:], TABLE[how], how, good, slow)

    look([])
    while res["kind"] == "none":
        while todo:
            size = todo.pop(0)
            batch = _spawn(size, keep)
            ended = time.time()
            kids += batch
            res["started"] = len(kids)
            if len(batch) < size:
                return unsure("a test program was started and did not finish. Something is holding programs up")
            time.sleep(2.0)
            still, refused = _held(batch)
            if refused:
                return unsure("Windows would not say what became of %d test programs" % refused)
            if not still and not held:
                if len(kids) + len(earlier) < MANY and todo:
                    continue                            # too few to say that
                return let_go_of("none")                # nothing is held at all
            held += still
            t_last = ended
            how = look(batch) or how
            seen = sum(1 for x in looks if x["new"])    # batches that were looked at
            if seen < 3:
                continue                                # two batches can fit an innocent program by luck
            fits = _suspects(looks, how, was_running, cleared) if how in TABLE and not blind else []
            if how == "reference" and 0.1 < (_unseen(looks, len(held)) or 0) < 0.8:
                continue                                # other programs' threads come and go, too. More test programs stand out from those
            if how == "reference" or blind or len(fits) == 1 and seen >= (3 if len(fits[0]) == 1 else 4):
                break                                   # settled. More batches only while it is not
        res.update(held=len(held), how=how, blind=blind)
        names = live()

        # Some programs let go late. Everybody gets SETTLE seconds, and what counts is who holds what THEN.
        while True:
            now, refused = _held(kids)
            if refused:
                return unsure("Windows would not say what became of %d test programs" % refused)
            if not now:
                return let_go_of("slow", [(0, p, names.get(p, "?")) for p in fits[0]] if len(fits) == 1 and len(fits[0]) == 1 and quiet(len(kids)) and len(held) >= HALF * len(kids) else [])     # few? Then luck can fit, too
            if keep is not None and (looks[-1]["rise"] or 0) <= 2:
                break                                   # skip the wait in selftest unless a monitor may still let go
            if time.time() - t_last >= SETTLE * (1 if len(now) > 2 else 2):     # the newest ones get their time, too
                break
            time.sleep(1.0)
        how = look([])
        res.update(left=len(now), how=how, blind=blind)
        if few(len(now)):
            return res
        hidden = _unseen(looks, len(now)) if how == "reference" else None
        if how == "reference" and hidden is None:
            res.update(kind="unclear", why="there is no handle on them that Windows shows me. That points at a driver, but I could not make sure that no program holds their threads")
        elif how == "reference" and hidden >= 0.3:
            res.update(kind="unclear", why="there is no handle on them that Windows shows me. But dead threads that it will not show me come and go together with them, so a program may be holding those")
        elif how == "reference" and len(now) < 0.9 * len(kids):
            res.update(kind="unclear", why="there is no handle on them that Windows shows me, which points at a driver. But only %d of %d stayed, and a driver would keep them all" % (len(now), len(kids)))
        elif how == "reference":
            res.update(kind="driver")
        elif how not in TABLE or blind:
            res.update(kind="unclear")
        else:
            i = TABLE[how]
            seen = _own_aside(looks, i)
            start, end = seen[0], dict(seen[-1], fresh=seen[-1]["mine"])
            fresh = end["mine"][i]
            gone = max(0, start["most"][i] - (end["least"][i] - fresh))         # claims on the earlier ones that were let go
            let_go = sum(x["fresh"][i] for x in looks) - fresh + gone           # claims that were there and are not any more
            slow = let_go > 2
            whole = _limits(start, end, i, how, slow=slow)
            calm = _limits(seen[-2], dict(end, fresh=[0, 0, 0]), i, how)       # nothing of ours was started while waiting, so whoever only has ours stood still
            busy, good = whole[1] is None or calm[1] is None, {}
            for them in fits:
                has = {p: end["claims"][i].get(p, 0) - start["claims"][i].get(p, 0) for p in them}
                # whoever let go of theirs meanwhile is dropped from the group. What is left has to explain it all
                has = {p: n for p, n in has.items() if n > 0 and n + gone >= 0.7 * them[p] * fresh - 2}
                if sum(n for p, n in them.items() if p not in has) * sum(x["fresh"][i] for x in looks) > 2 * let_go + 2:
                    continue                            # it says somebody let go, and nobody did
                moved = sum(end["claims"][i].get(p, 0) - seen[-2]["claims"][i].get(p, 0) for p in them)
                # (a holder opens and closes things of its own, too: one more or less for each look)
                if has and any(_in(sum(has.values()), whole[k], (len(looks), len(looks) + gone)) and _in(moved, calm[k], (2, 2)) for k in (0, 1)):
                    good[tuple(sorted(has))] = sorted(((n, p, names.get(p, "?")) for p, n in has.items()), reverse=True)
            good = list(good.values())
            sure = quiet(fresh) and len(good) == 1 and len(good[0]) == 1 and len(now) >= 0.9 * len(kids)       # one program holds everything: luck cannot do that
            if good and not sure and checks and not any(map(watched, good)):
                checks -= 1
                why, good = once_more(good, slow)
                if why:
                    return unsure(why)
                if not res["left"]:
                    return let_go_of("slow")
                if few(res["left"]):
                    return res
            if any(map(watched, good)):
                res.update(kind="unclear", why="handles on this script look like claims on the test programs. I cannot rule out a monitor")
                return res
            if len(good) > 1 and all(len(has) == 1 for has in good):
                good = [sorted((has[0] for has in good), key=lambda h: abs(h[0] - fresh))[:4]]          # each fits alone: say so
            elif len(good) == 1:
                res["shared"] = len(good[0]) > 1
            if len(good) == 1 and all(p == 4 for _, p, _ in good[0]):
                res.update(kind="driver", how="handle", holders=good[0])
            elif len(good) == 1 and all(p != 4 for _, p, _ in good[0]):
                res.update(kind="program", holders=good[0])
            elif (not todo or not checks) and again and keep is None:
                time.sleep(CALM)
                return diagnose(earlier=list(earlier) + kids, again=False, parent_start=looks[-1]["base"])
            elif not todo or not checks:
                res.update(kind="unclear", why="other programs start and end so fast right now that I cannot tell them from my own. Try again when this PC is calmer" if busy else "")
            else:
                cleared |= {frozenset(them) for them in fits}                   # not them, then. Look further
    return res


def piles(dead, floor=100):
    """Dead programs that pile up without a system wide leak. Returns (likely hoarders, how many more are
    held by handles of somebody else, every program that holds enough claims to be that somebody).
    Windows does not show a normal user WHICH dead program a claim is on. So this is the best fit, never
    proof: a HOARDER started them all, and holds at least one claim of the right kind for each. Being the
    parent is not enough, somebody else may hold them. So when another program could hold them just as well,
    nobody is called a hoarder. (Just as well: it has enough claims, and more than one for every running program or thread.
    With fewer than that they can all be on running programs. Then the parent comes first, and the others are
    shown as rivals. System [4] has thousands on a healthy PC, so it always could, and that says nothing.)
    A parent only counts if it was born before the child, because ids get reused."""
    born, names, running = live(born=True), live(), len(live_threads())
    try:
        procs, threads, _both = claims_by_owner()
    except OSError:
        procs = threads = None

    def enough(p, c):                                   # 1 in 50 off, for what changed between two looks
        return all(t.get(p, 0) >= 0.98 * c[k] for t, k in ((procs, "program"), (threads, "thread")))

    def most(p, c):                                     # half of them or more, whichever way they are held. A few always belong to somebody else
        return 2 * (min(procs.get(p, 0), c["program"]) + min(threads.get(p, 0), c["thread"])) >= sum(c.values())

    def rivals(p, c, strong=True):
        has = {q: procs.get(q, 0) + threads.get(q, 0) for q in set(procs) | set(threads) if q not in (4, p) and enough(q, c)}
        more = lambda q: c["program"] and procs.get(q, 0) > len(born) or c["thread"] and threads.get(q, 0) > running
        return sorted((q for q in has if more(q) or not strong), key=lambda q: has[q])

    by_parent = collections.defaultdict(collections.Counter)
    for d in dead:
        if d["parent"] != 4 and d["held_by"] != "loose" and d["parent"] in born and born[d["parent"]] <= d["born"]:
            by_parent[d["parent"]][d["held_by"]] += 1
    # Whoever keeps a pile never has fewer claims than that. A busy program that only opens and closes a lot does,
    # sooner or later. So while there is a rival, look again for up to ten seconds and go by the lowest count of each.
    for _ in range(20):
        if procs is None or not any(sum(c.values()) >= floor and enough(p, c) and rivals(p, c) for p, c in by_parent.items()):
            break
        time.sleep(0.5)
        try:
            again = claims_by_owner()
        except OSError:
            break
        procs, threads = ({p: min(n, new.get(p, 0)) for p, n in old.items()} for old, new in ((procs, again[0]), (threads, again[1])))
    out, explained, could = [], collections.Counter(), set()
    for p, c in sorted(by_parent.items(), key=lambda kv: -sum(kv[1].values())):
        n = sum(c.values())
        if n >= floor and procs is not None and enough(p, c) and rivals(p, c):
            could |= {p} | set(rivals(p, c))
        elif n >= floor and procs is not None and enough(p, c):
            how = "process" if c["thread"] <= 0.1 * n else ("thread" if c["program"] <= 0.1 * n else "both")
            out.append({"pid": p, "name": names.get(p, "?"), "count": n, "how": how, "rivals": ["%s [%d]" % (names.get(q, "?"), q) for q in rivals(p, c, False)]})
            explained.update(c)
    rest = collections.Counter(d["held_by"] for d in dead if d["held_by"] != "loose") - explained
    maybe = []
    if sum(rest.values()) >= floor and procs is not None:
        named = {h["pid"] for h in out}
        maybe = [{"pid": p, "name": names.get(p, "?"), "count": procs.get(p, 0) + threads.get(p, 0)}
                 for p in set(procs) | set(threads) if p not in named and (most(p, rest) or p in could)]
        maybe.sort(key=lambda m: abs(m["count"] - sum(rest.values())))
    return out, sum(rest.values()), maybe


def say_hoarders(hs):
    if any(h["pid"] == 4 for h in hs):
        print("   Leave System [4] alone. A restart clears the pile.")
        return
    for h in hs:
        print("   A HOARDER, %s: %s [%d]. It started %d of them, and it holds enough claims to be keeping them all%s." % (
            "maybe" if h["rivals"] else "most likely", h["name"], h["pid"], h["count"], {"thread": " (by their threads)", "both": " (some by their threads)"}.get(h["how"], "")))
        if h["rivals"]:
            print("   It comes first because it started them. But %d other program%s enough claims to be it, too: %s%s." % (
                len(h["rivals"]), " has" if len(h["rivals"]) == 1 else "s have", ", ".join(h["rivals"][:20]), " and more" if len(h["rivals"]) > 20 else ""))
    print("   Windows does not show which claim is on which program, so that is the best fit, not proof.")
    print("   The gentle fix: close or restart it, then run  python zombie_alarm.py count  again. If the pile is")
    print("   gone, that was the one. If it is not, that program is innocent, or somebody else holds them as well.")


def say_diagnosis(res):
    print("\nWHO IS HOLDING THEM?")
    if res["kind"] == "unsure":
        print("   No clear answer: %s. Try again in a minute." % res["why"])
        return
    print("   started %d tiny programs and let them exit: %d still held after 2 seconds." % (res["started"], res["held"]))
    if 0 < res["left"] < res["held"] and not res["few"]:
        print("   Some were let go late. %d were still held after %.0f seconds, and those are the leak." % (res["left"], SETTLE))
    what = {"thread": "their threads", "both": "programs and their threads"}.get(res["how"], "programs")
    if res["kind"] == "none":
        print("   None of the new test programs stayed. That does not rule out an older pile.")
    elif res["kind"] == "slow":
        print("   Something holds each closed program for some seconds and then lets go. That is slow, not a leak:")
        print("   new ones do not pile up because of it.")
        for g, pid, name in res["holders"][:1]:
            print("   It looks like %s [%d]." % (name, pid))
    elif res["kind"] == "program":
        if res["shared"] and any(g >= 0.9 * res["left"] for g, _, _ in res["holders"]):
            print("   MORE THAN ONE program holds them. Each one is thrown away only after the last of these has let go of it:")
        elif res["shared"]:
            print("   No single program holds them all. These share them, and together that is all of them:")
        elif len(res["holders"]) > 1:
            print("   Each of these programs could be the one that holds them, and I cannot tell which. So some of them may be innocent:")
        for g, pid, name in res["holders"]:
            print("   %s: %s [%d] picked up %d new claims on %s in that time." % (
                "Maybe" if len(res["holders"]) > 1 and not res["shared"] else "A PROGRAM is holding them", name, pid, g, what))
        print("   The gentle fix: close or restart %s. Windows throws the whole pile away" % ("those programs, one at a time" if len(res["holders"]) > 1 else "that one program"))
        print("   the moment %s closes. No reboot needed. If it comes back, that program has the bug." % ("the last of them" if res["shared"] else "the holder"))
        if len(res["holders"]) > 1 and not res["shared"]:
            print("   After each one, run  python zombie_alarm.py check -n 40.  Healthy means that was the one.")
    elif res["kind"] == "unclear":
        print("   Something is holding %s, and I cannot tell who. I will not guess." % what)
        if res["why"]:
            print("   What I saw: %s." % res["why"])
        if res["blind"]:
            print("   Windows would not show me the list of open handles. An administrator prompt may help.")
        else:
            print("   It could be several programs with an uneven share, or a driver. Close programs one at a time and")
            print("   run  python zombie_alarm.py check -n %d  after each. When it turns healthy, that was the one." % (200 if res["few"] else 40))
        print("   System Informer, run as administrator, can show every handle on a dead program.")
    elif res["how"] == "handle":
        print("   The handles on them sit in Windows' own System process [4]. No app lives there: a DRIVER")
        print("   opened them and never closed them. Closing apps will not help. Next:  python zombie_alarm.py driver")
    else:
        print("   NO program has a claim on them: no handle on them, and none on any of their threads. Only a DRIVER,")
        print("   or Windows itself, can hold a dead program that way.")
        print("   Closing apps will not help. Next:  python zombie_alarm.py driver")


def _old_pile():
    """When only the combined count points to a pile, give a short burst time to clear."""
    dead, denied = dead_pile()[:2]
    if COMBINED <= len(dead) + len(denied) < PILE:
        bare = sum(1 for d in dead if d["held_by"] == "loose")
        if max(bare, len(dead) - bare) < 100:
            time.sleep(5.0)
            return dead_pile()[:2]
    return dead, denied


def say_pile(dead, hs, others, maybe, off=0, say_healthy=True):
    """What is on the books when the test itself is healthy. off: how many more a normal user may not look at.
    Returns the exit code."""
    bare = sum(1 for d in dead if d["held_by"] == "loose")
    if hs:
        print("   No system wide leak. But %d dead programs are on the books. The best explanation:" % len(dead))
        say_hoarders(hs)
    if others >= 100:
        print("   %d %sdead programs are held by somebody, and I cannot prove who. New ones are thrown away as they should be." % (others, "more " if hs else ""))
        if maybe:
            print("   %d running program%s enough claims for all or most of them. The closest fit first:" % (len(maybe), " holds" if len(maybe) == 1 else "s hold"))
            for m in maybe[:8]:
                print("      %s [%d]" % (m["name"], m["pid"]))
            if len(maybe) > 8:
                print("      and %d more" % (len(maybe) - 8))
        if any(m["pid"] == 4 for m in maybe):
            print("   System [4] is Windows itself. It holds thousands on a healthy PC, too, so it proves nothing.")
            print("   Leave System alone. A restart clears the pile.")
        else:
            print("   Several apps may share them. Run  python zombie_alarm.py count  after closing each app.")
    if bare >= 100:
        print("   %d dead programs have no handle on them that Windows shows me, and new ones are thrown away as they" % bare)
        print("   should be. Most likely they are left over from a driver leak that has stopped. They go at the next restart.")
    if off >= 100:
        print("   %d dead programs are off limits to a normal user. An administrator prompt may show more." % off)
    if hs or others >= 100 or bare >= 100:
        return 1
    total = len(dead) + off
    if total >= COMBINED:
        print("   A pile of %d dead programs in all, including %d off limits. I cannot tell who keeps them." % (total, off))
        print("   Run  python zombie_alarm.py count  again in a minute to see if it is growing.")
        return 1
    if say_healthy:
        print("   Healthy. %d dead programs are on the books right now, which is normal in small numbers." % total)
    return 0


def cmd_who():
    dead, denied, _, _fresh = dead_pile()
    bare = sum(1 for d in dead if d["held_by"] == "loose")
    print("%s  %d dead programs on the books: handles hold %d, no handle at all on %d (+%d off limits)" % (
        time.strftime("%H:%M:%S"), len(dead), len(dead) - bare, bare, len(denied)))
    res = diagnose()
    say_diagnosis(res)
    if res["kind"] in ("none", "slow"):
        dead, denied = _old_pile()                      # that took a while, so count again
        return say_pile(dead, *piles(dead), off=len(denied))
    return 2 if res["kind"] == "unsure" else 1


# ----------------------------------------------------------------------------- name the driver
def pool_tags():
    """{tag: records outstanding}. Every piece of kernel memory carries a 4 letter tag naming its maker."""
    buf = _query(22, 0x100000)
    out = {}
    for i in range(struct.unpack_from("<L", buf, 0)[0]):
        o = 8 + i * 40
        pa, pf = struct.unpack_from("<LL", buf, o + 4)
        na, nf = struct.unpack_from("<LL", buf, o + 24)
        out[buf.raw[o:o + 4]] = ((pa - pf) & 0xFFFFFFFF) + ((na - nf) & 0xFFFFFFFF)
    return out


def kernel_modules():
    """File path of every loaded driver and kernel module."""
    buf = _query(11, 0x80000)
    root = os.environ.get("SystemRoot", r"C:\Windows")
    out = []
    for i in range(struct.unpack_from("<L", buf, 0)[0]):
        o = 8 + i * 296
        p = buf.raw[o + 40:o + 296].split(b"\0", 1)[0].decode("mbcs", "replace")
        if p.lower().startswith("\\systemroot\\"):
            p = root + p[11:]
        elif p.startswith("\\??\\"):
            p = p[4:]
        elif p.lower().startswith("\\windows\\"):
            p = root[:2] + p
        elif not (len(p) > 1 and p[1] == ":"):
            p = os.path.join(root, "System32", "drivers", os.path.basename(p))
        out.append(p)
    return out


def _version_string(data, key):
    """A string from the file's version block. A real entry reads: length, value length, type 1,
    key, value. Checking the type and the value length skips plain lists of key names, which
    some Windows files carry and which would otherwise be read as the value."""
    k = key.encode("utf-16-le") + b"\0\0"
    i = data.find(k)
    while i >= 0:
        if i >= 6:
            vlen, typ = struct.unpack_from("<HH", data, i - 4)
            if typ == 1 and 0 < vlen < 200:
                raw = data[i + len(k):i + len(k) + 2 * vlen + 4].decode("utf-16-le", "ignore")
                val = raw.lstrip("\0").split("\0")[0].strip()
                if val:
                    return val[:48]
        i = data.find(k, i + 2)
    return ""


def _carries(data, tag):
    """Does this driver file use the tag? The 4 letters by chance inside a longer word do not count. In code the tag is
    a number, and the instruction after it often starts with a byte that reads as a letter, so there the byte before
    decides: mov register (B8 to BF), or a store on the stack (C7 44 24 and the place)."""
    t = re.escape(tag)
    return tag in data and re.search(rb"(?<!\w)" + t + rb"(?!\w)|[\xb8-\xbf]" + t + rb"|\xc7\x44\x24." + t, data, re.S) is not None


def scan_modules(extra_tags=()):
    """Read each loaded driver's file once: who made it, and which telltale names and tags are inside.
    Imports are plain text in the file, so no debugger is needed."""
    rows, unread = [], 0
    for p in kernel_modules():
        try:
            with open(p, "rb") as f:
                data = f.read()
        except OSError:
            unread += 1
            continue
        rows.append({"file": os.path.basename(p), "path": p,
                     "company": _version_string(data, "CompanyName"), "version": _version_string(data, "FileVersion"),
                     "date": time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(p))),
                     "imports": [n for n in NEEDLES if n.encode() in data],
                     "tags": [t for t in extra_tags if _carries(data, t)]})
    return rows, unread


_DEVICES = None


def devices_for(sys_file):
    """Which devices does this driver file run? Read from the registry: service -> devices."""
    global _DEVICES
    import winreg
    base = r"SYSTEM\CurrentControlSet"
    if _DEVICES is None:
        by_file, by_service = collections.defaultdict(list), collections.defaultdict(list)

        def subkeys(key):
            i = 0
            while True:
                try:
                    yield winreg.EnumKey(key, i)
                except OSError:
                    return
                i += 1
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + r"\Services") as k:
                for name in list(subkeys(k)):
                    try:
                        with winreg.OpenKey(k, name) as s:
                            img = str(winreg.QueryValueEx(s, "ImagePath")[0])
                        by_file[img.replace("/", "\\").rsplit("\\", 1)[-1].strip('" ').lower()].append(name.lower())
                    except OSError:
                        pass
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + r"\Enum") as e:
                for bus in list(subkeys(e)):
                    try:
                        with winreg.OpenKey(e, bus) as kb:
                            for dev in list(subkeys(kb)):
                                with winreg.OpenKey(kb, dev) as kd:
                                    for inst in list(subkeys(kd)):
                                        try:
                                            with winreg.OpenKey(kd, inst) as ki:
                                                svc = str(winreg.QueryValueEx(ki, "Service")[0]).lower()
                                                try:
                                                    nm = winreg.QueryValueEx(ki, "FriendlyName")[0]
                                                except OSError:
                                                    nm = winreg.QueryValueEx(ki, "DeviceDesc")[0]
                                            nm = str(nm).split(";")[-1]
                                            if nm not in by_service[svc]:
                                                by_service[svc].append(nm)
                                        except OSError:
                                            pass
                    except OSError:
                        pass
        except OSError:
            pass
        _DEVICES = (by_file, by_service)
    by_file, by_service = _DEVICES
    out = []
    for svc in by_file.get(sys_file.lower(), []):
        out += [d for d in by_service.get(svc, []) if d not in out]
    return out


def _show(tag):
    return "".join(chr(c) if 32 < c < 127 else ("_" if c == 32 else ".") for c in tag)


def fingerprint(keep=None, k=150, rounds=2):
    """Which kernel memory tags grow by a whole number of records per dead program that stays held?
    Returns (tags {tag: records per dead program}, held, started), or None if Windows hides the table.
    Under nine in ten held, the counts cannot be matched to the programs, so there are no tags.
    Started 0 means that the test could not be finished."""
    try:
        before = pool_tags()
    except OSError:
        return None
    found, held_all, started = None, 0, 0
    for _ in range(rounds):
        kids = _spawn(k, keep)
        time.sleep(3.0)
        still, refused = _held(kids)
        held = len(still)
        if len(kids) < k or refused:
            return {}, held_all + held, 0               # the test could not be finished: no counts to go by
        try:
            after = pool_tags()
        except OSError:
            return None
        held_all += held
        started += len(kids)
        if held < 0.9 * k:
            return {}, held_all, started
        # Count in units of one dead program that stayed: the growth of Proc, the tag on the record
        # Windows keeps for every program. A leaking driver holds EVERY program that starts, not only
        # the test ones (and each test one brings a console helper), so dividing by the number of
        # test programs is thrown off by anything else that starts meanwhile. Measured: it was.
        # It can also come out a little UNDER the number held, when other programs finish closing
        # meanwhile (measured: 81 for 100 held). The other tags of a dead program move with it.
        grew = after.get(b"Proc", 0) - before.get(b"Proc", 0)
        unit = grew if grew >= 0.5 * held else held
        this = {}
        for tag, v in after.items():
            per = (v - before.get(tag, 0)) / unit
            if per >= 0.9 and abs(per - round(per)) <= 0.1:
                this[tag] = int(round(per))
        found = this if found is None else {t: m for t, m in this.items() if found.get(t) == m}
        before = after
    return found, held_all, started


def cmd_driver(known=False, info=None):
    """known=True: the doctor has already shown that a driver holds them. On its own, this command finds
    that out first: the list below is a list of suspects, and it must never send anybody to switch a
    device off on a healthy PC, or when a program is the one to blame.
    info: a dict that gets the fingerprint and the ranked suspects, for --json."""
    leaking, tags, matched = known, {}, False
    if not known:
        parent_start = parent_handles()
        word, held, kids, why = sure_test(6, 3.0)
        if word == "unsure" and not held:
            print("   No clear answer, so no driver is accused. Try again in a minute.")
            return 2
        if held:
            res = diagnose(earlier=kids, parent_start=parent_start)
            say_diagnosis(res)
            if res["kind"] != "driver":
                return {"none": 2, "unsure": 2, "slow": 0}.get(res["kind"], 1)
            leaking = True
            print()
    if leaking:
        print("%s  starting 300 tiny programs in two batches and watching kernel memory (about 15 seconds)..." % time.strftime("%H:%M:%S"))
        fp = fingerprint()
        if fp is None:
            print("   Windows would not show the kernel memory table to a normal user here. Run this from an")
            print("   administrator prompt to get the fingerprint. Without it the list below is in no useful order.")
        else:
            tags, held, started = fp
            matched = held >= 0.9 * started
            if not started:
                print("   The test programs could not all be started and looked at, so there is no fingerprint.")
                print("   The list below is in no useful order.")
            elif not held:
                leaking = False
                print("   All %d were thrown away this time, so the leak has stopped by itself for now." % started)
            elif not matched:
                print("   Only %d of %d stayed this time. That is still a leak, but the memory counts cannot be matched" % (held, started))
                print("   to it, so there is no fingerprint. The list below is in no useful order.")
    unknown = [t for t in tags if t not in NORMAL_TAGS and t not in TAG_MAKERS]
    try:
        rows, unread = scan_modules(unknown)
    except OSError as e:
        print("   Windows would not list the loaded drivers to a normal user (%s). Try an administrator prompt." % e)
        return 2
    # A tag found on its own in a Windows file might be Windows' own memory. Give other drivers the benefit of the doubt.
    windows_own = {}
    for r in rows:
        if "microsoft" in r["company"].lower():
            for t in r["tags"]:
                if t not in windows_own or r["file"].lower() == "ntoskrnl.exe":
                    windows_own[t] = r["file"]
    carried = {t: [r["file"] for r in rows if t in r["tags"]] for t in unknown if t not in windows_own}
    strong = [t for t in tags if t in TAG_MAKERS or carried.get(t)]
    if tags:
        print("\nFINGERPRINT: kernel memory that grew by a whole number of records per dead program, both times")
        for tag in sorted(tags, key=lambda t: (0 if t in strong else 2 if t in NORMAL_TAGS else 1, t)):
            if tag in NORMAL_TAGS:
                note = "normal: part of every dead program Windows is made to keep"
            elif tag in TAG_MAKERS:
                note = "EXTRA: made by %s (%s)" % TAG_MAKERS[tag]
            elif tag in windows_own:
                note = "Windows' own (this tag is inside %s): it comes along, it blames nobody" % windows_own[tag]
            elif carried.get(tag):
                note = "EXTRA: not Windows' own. This tag is inside: %s" % ", ".join(carried[tag][:4])
            else:
                note = "extra, but no loaded driver file carries this tag, so it cannot be traced from here"
            print("   %-4s x%d   %s" % (_show(tag), tags[tag], note))
        if not strong:
            print("   I could not trace a separate memory tag to a driver.")
            print("   So there is no fingerprint to rank by. The list below is every driver that could do it.")
    wanted = {TAG_MAKERS[t][0] for t in tags if t in TAG_MAKERS}
    suspects = []
    for r in rows:
        if "microsoft" in r["company"].lower():
            continue
        why = []                                        # a routine of the trace counts only for a driver that gets involved with programs at all
        if any(n in r["imports"] for n in WATCHES_STARTS):
            why.append("it is told about every program that starts")
        if "PsLookupProcessByProcessId" in r["imports"]:
            why.append("it looks programs up by id (which takes a claim it must give back)")
        hit = sorted(wanted & set(r["imports"])) if why else []
        if hit:
            why.append("it uses %s, the maker of the EXTRA tag above" % ", ".join(hit))
        mine = [t for t in r["tags"] if t in carried]
        if mine:
            why.append("the EXTRA tag %s is inside its file" % ", ".join(_show(t) for t in mine))
        if why:
            suspects.append((2 * len(hit) + 2 * len(mine) + len(why), r, why, bool(hit or mine)))
    suspects.sort(key=lambda s: -s[0])
    if info is not None:
        info["fingerprint"] = sorted(_show(t) for t in tags)
        info["extra"] = sorted(_show(t) for t in strong)
        info["suspects"] = [s[1]["file"] for s in suspects]
        info["top"] = [s[1]["file"] for s in suspects if s[3]]
    print("\nDRIVERS THAT ARE NOT MICROSOFT'S AND GET INVOLVED WHEN A PROGRAM STARTS  (%d loaded modules read, %d unreadable)" % (len(rows), unread))
    if not suspects:
        print("   none found.")
    for i, (_score, r, why, top) in enumerate(suspects, 1):
        runs = devices_for(r["file"])
        print("   %d. %s%s   %s, version %s, file dated %s" % (i, r["file"], "   <-- TOP SUSPECT" if top else "", r["company"] or "(no company name)", r["version"] or "?", r["date"]))
        if runs:
            print("        runs: " + "; ".join(runs[:4]))
        print("        why:  " + "; ".join(why))
    if not leaking:
        print("\nNOTHING TO DO. This PC is not leaking. Do not switch anything off because it is on this list.")
        return 0
    if not suspects:
        print("\nWHAT TO DO: a driver is holding them, but none of the ones I can read stands out. Install the newest")
        print("drivers for this PC, restart, and run  python zombie_alarm.py check -n 40")
        return 1
    if any(x[3] for x in suspects):
        print("\nWHAT TO DO: start with the TOP SUSPECT.")
    else:
        print("\nWHAT TO DO: nothing points at one of these. Go down the list, one at a time.")
    print("   1. Look for a newer driver first, install it, and run  python zombie_alarm.py check -n 40")
    print("   2. No newer one, or no change? If nothing you use depends on its device (a graphics chip with no")
    print("      monitor on it, a gadget you unplugged), disable that device in Device Manager and check again.")
    print("      Never disable what your screen, your disks or your network run on.")
    print("If all 40 are thrown away then, you found it: tell its maker. If not, switch the device back on and")
    print("try the next one. What already piled up only goes away with a restart: nothing can safely take a")
    print("claim back from a driver.")
    return 1


# ----------------------------------------------------------------------------- the alarm
def _user_is_busy():
    """True while a full screen game, a presentation or a full screen video is up: never pop a box then."""
    try:
        state = ctypes.c_int(0)
        if ctypes.WinDLL("shell32").SHQueryUserNotificationState(ctypes.byref(state)) == 0:
            return state.value in (2, 3, 4)
    except Exception:
        pass
    return False


def _box(title, text, seconds=0):
    u32 = ctypes.WinDLL("user32")
    flags = 0x30 | 0x40000 | 0x10000            # warning icon, on top, to the front
    try:
        f = u32.MessageBoxTimeoutW
        f.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT, wintypes.WORD, wintypes.DWORD]
        f(None, text, title, flags, 0, int(seconds * 1000))
    except AttributeError:
        u32.MessageBoxW(None, text, title, flags)


def cmd_alarm(args):
    home = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "zombie-alarm")
    os.makedirs(home, exist_ok=True)
    log_file = os.path.join(home, "alarm.log")

    def log(msg):
        try:
            if os.path.exists(log_file) and os.path.getsize(log_file) > 262144:
                with open(log_file, "rb") as f:
                    tail = f.read()[-131072:]
                with open(log_file, "wb") as f:
                    f.write(tail[tail.find(b"\n") + 1:])
            with open(log_file, "a", encoding="utf-8") as f:
                f.write("%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
        except OSError:
            pass
        print(msg)

    if args.demo:
        _box("Zombie Alarm (this is only a demo)", "This is what the alarm looks like.\n\nNothing is wrong. It closes by itself.", args.demo)
        log("demo box shown for %g s" % args.demo)
        return 0
    if _user_is_busy():
        log("skipped: a full screen app is up")
        return 0
    try:
        return _alarm_look(args, home, log)
    except Exception as e:                      # no window and no console: the log is the only witness
        log("COULD NOT RUN THE TEST: %s: %s" % (type(e).__name__, e))
        return 2


def _alarm_look(args, home, log):
    state_file = os.path.join(home, "state.json")
    parent_start = parent_handles()
    word, held, kids, why = leak_test(6, 3.0)
    if held:                                    # one reading proves nothing: look twice. One of six is enough to look, some keep only a few
        time.sleep(5.0)
        first = list(kids)
        word, held, more, why = leak_test(6, 3.0)
        kids += more
        if held or any(_held(first)):
            word = "LEAKING"                    # some of the first or some of the new ones are still there. The closer look tells a leak from a slow one
    try:
        with open(state_file, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    here = os.path.abspath(__file__)

    def tell(key, what, text):
        """One box per kind of trouble, then quiet for --quiet-hours."""
        if time.time() - state.get(key, 0) < args.quiet_hours * 3600:
            log(what + " (already told you, staying quiet)")
            return 1
        state[key] = time.time()
        try:
            with open(state_file, "w", encoding="utf-8") as f:
                json.dump(state, f)
        except OSError:
            pass
        log(what + ": showing the box")
        _box("Zombie Alarm", text + "\n\nTo see the details, open a terminal and run:\n\n    python \"%s\"\n\n"
             "(I will stay quiet about this for %g hours.)" % (here, args.quiet_hours))
        return 1

    if word == "LEAKING":
        res = diagnose(earlier=kids, parent_start=parent_start)
        kind = res["kind"]
        one_of = len(res["holders"]) > 1 and not res["shared"]
        who = (" or " if one_of else ", ").join("%s [%d]" % (n, p) for _, p, n in res["holders"])
        if kind == "unsure":
            log("unsure: it looked like a leak twice, and then the closer look could not be finished: " + res["why"])
            return 2
        if kind in ("none", "slow"):
            log("%s%s" % ("slow: held for some seconds, then thrown away. Not a leak" if kind == "slow" else "none: it looked like a leak twice, and then it stopped", (" (%s)" % who) if who else ""))
            word = kind                         # new ones are fine. The old pile is looked at below
        elif res["few"]:
            return tell("told", "LEAKING a few: %s" % res["why"],
                        "Something keeps some of the closed programs for good, not all of them. I could not tell what.\n\n"
                        "The PC will get slower the longer it stays on. A restart clears it.")
        else:
            return tell("told", "LEAKING, held by %s%s" % ({"unclear": "something I cannot name"}.get(kind, "a " + kind), (" " + who) if who else ""),
                        "Windows has stopped throwing closed programs away.\n\n"
                        "The PC will get slower the longer it stays on.\n\n"
                        + {"driver": "A DRIVER is holding them, so closing apps will not help.",
                           "program": ("Each of these programs could be the one that holds them, and I could not tell which: %s. Close or restart one, then test again." if one_of
                                       else "These programs are holding them together: %s. All of them have to be closed or restarted before everything is free again." if res["shared"]
                                       else "A PROGRAM is holding them: %s. Closing or restarting it frees them.") % who,
                           "unclear": "Something is holding them, and I could not tell what."}[kind])
    dead, denied, _now, _fresh = dead_pile()
    if len(dead) + len(denied) >= PILE:
        hs, others, _maybe = piles(dead, floor=PILE)
        loose = lambda: sum(1 for d in dead if d["held_by"] == "loose") + len(denied)
        big = {h["pid"] for h in hs}
        if big or others + loose() >= PILE:     # look twice here too
            time.sleep(5.0)
            dead, denied, _now, _fresh = dead_pile()
            hs, others, _maybe = piles(dead, floor=PILE)
            others += sum(h["count"] for h in hs if h["pid"] == 4)
            hs = [h for h in hs if h["pid"] != 4]
            again = [h for h in hs if h["pid"] in big] or hs            # it may take the second look to see whose pile it is
            if again:
                h, too = again[0], len(again[0]["rivals"])
                more = " It can also be %s%s." % (", ".join(h["rivals"][:4]), " or one of %d more" % (too - 4) if too > 4 else "") if too else ""
                return tell("hoard", "HOARDER, %s %s [%d]: %d dead programs.%s" % ("maybe" if too else "most likely", h["name"], h["pid"], h["count"], more),
                            "%d closed programs are still on Windows' books. %s started them, and %s.%s\n\n"
                            "The PC will get slower the longer they are kept.\n\n"
                            "Close or restart it. If it was the one, they are gone at once." % (
                                h["count"], h["name"], "it may be the one keeping them" if too else "it is most likely the one keeping them", more))
            if others + loose() >= PILE:
                others += loose()
                return tell("pile", "A PILE: %d dead programs, held by something I cannot name" % others,
                            "%d closed programs are still on Windows' books, and something keeps them. I could not tell what.\n\n"
                            "New ones are thrown away as they should be. A restart clears the pile." % others)
    if word in ("slow", "none"):
        return 0
    log("%s (%d of 6 still held, %d dead programs on the books)%s" % (word, len(held), len(dead), (": " + why) if why else ""))
    return 0 if word == "healthy" else 2


# ----------------------------------------------------------------------------- doctor and selftest
def cmd_doctor(args):
    parent_start = parent_handles()
    word, held, kids, why = sure_test(args.n, args.wait)
    out = {"test": word, "held": len(held), "n": max(args.n, len(kids)), "kind": "none", "how": "", "culprits": []}
    if word == "healthy":
        code = 0
    elif not held:
        out.update(kind="unsure", why=why)
        print("   No clear answer. Try again in a minute.")
        code = 2
    else:
        print("   Making sure, and finding out who (up to two minutes)...")
        res = diagnose(earlier=kids, parent_start=parent_start)
        say_diagnosis(res)
        out.update(kind=res["kind"], how=res["how"], shared=res["shared"], culprits=[{"pid": p, "name": n, "count": g} for g, p, n in res["holders"]], left=res["left"], why=res["why"])
        if res["kind"] == "driver" and not args.quick:
            print()
            cmd_driver(known=True, info=out)
        code = {"none": 2, "unsure": 2, "slow": 0}.get(res["kind"], 1)
    if out["kind"] in ("none", "slow"):                 # new ones are gone. And the old ones?
        dead, denied = _old_pile()
        hs, others, maybe = piles(dead)
        out.update(pile=len(dead), off_limits=len(denied), hoarders=hs)
        if say_pile(dead, hs, others, maybe, len(denied), say_healthy=word == "healthy"):
            code = 1
            if out["kind"] == "slow":
                out["slow_holders"] = out["culprits"]
            out.update(kind="hoarder" if hs else "unclear", how=hs[0]["how"] if hs else "pile", culprits=hs, maybe=maybe)
        elif code == 2:
            out.update(kind="unsure", why="the first test found held programs but the closer look could not repeat it")
    if args.json:
        print("JSON " + json.dumps(out))
    return code


def cmd_selftest():
    """Fake the disease with this script as the culprit, and check that every step calls it right."""
    keep, ok = [], True

    def step(name, good, detail):
        nonlocal ok
        ok = ok and good
        print("   %s  %s: %s" % ("PASS" if good else "FAIL", name, detail))

    print("SELFTEST: this script will hold on to its own dead children, exactly like a leaking program.")
    parent_start = parent_handles()
    word, held, kids, _why = leak_test(6, 1.0, keep)
    step("the 3 second test sees it", word == "LEAKING", "%d of 6 still held -> %s" % (len(held), word))
    res = diagnose(keep, kids, parent_start=parent_start)
    me = os.getpid()
    named = [p for _, p, _ in res["holders"]]
    step("it says PROGRAM, not driver", res["kind"] == "program", "kind = %s" % res["kind"])
    step("it names the culprit", named == [me], "named %s, and this script is [%d]" % (", ".join("%s [%d]" % (n, p) for _, p, n in res["holders"]) or "nobody", me))
    fp = fingerprint(keep, k=100, rounds=2)
    if fp is None:
        print("   SKIP  kernel memory table: Windows hides it from a normal user here")
    else:
        tags, h, s = fp
        odd = sorted(_show(t) for t in tags if t not in NORMAL_TAGS)
        step("kernel memory grows per held program", NORMAL_TAGS <= set(tags) and h == s,
             "%d of %d held; tags: %s" % (h, s, ", ".join("%s x%d" % (_show(t), m) for t, m in sorted(tags.items())) or "none"))
        if odd:
            print("   NOTE  also grew on this Windows build: %s. The driver hunt checks each such tag against" % ", ".join(odd))
            print("         Windows' own files before it blames anyone.")
    all_kids = kids + res["kids"]
    for p in keep:
        _let_go(p)
    keep.clear()
    time.sleep(1.5)
    left, refused = _held(all_kids)
    step("letting go frees them at once", not left and not refused, "%d of %d still held after this script let go%s" % (
        len(left), len(all_kids), ". Windows would not say what became of %d" % refused if refused else ""))
    word, held, _, _why = leak_test(6, 3.0)
    step("and the real test now gives a clear answer", word in ("healthy", "LEAKING"),
         "%s (%d of 6 held). %s" % (word, len(held), "This PC is fine." if word == "healthy" else "That one is REAL: run the doctor."))
    print("SELFTEST %s" % ("PASSED" if ok else "FAILED"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description="Does Windows still throw closed programs away?")
    ap.add_argument("command", nargs="?", default="doctor", choices=["doctor", "check", "count", "who", "driver", "alarm", "selftest"])
    ap.add_argument("-n", type=int, default=6, help="how many tiny test programs to start (default 6)")
    ap.add_argument("--wait", type=float, default=3.0, help="seconds to give Windows to throw them away (default 3)")
    ap.add_argument("--quiet-hours", type=float, default=12.0, help="alarm: do not repeat the box for this long (default 12)")
    ap.add_argument("--demo", type=float, default=0, metavar="SECONDS", help="alarm: just show what the box looks like")
    ap.add_argument("--json", action="store_true", help="doctor, check and count: also print the answer as one JSON line")
    ap.add_argument("--quick", action="store_true", help="doctor: skip the 15 second driver hunt")
    args = ap.parse_args()
    if not 1 <= args.n <= 500 or not 0.5 <= args.wait <= 60:
        ap.error("-n must be 1 to 500 and --wait 0.5 to 60")
    if args.json and args.command not in ("doctor", "check", "count"):
        ap.error("--json works with the doctor, check and count")
    k32.SetPriorityClass(k32.GetCurrentProcess(), 0x40)         # idle priority: never compete with a game
    if args.command == "check":
        word, held, kids, why = leak_test(args.n, args.wait)
        slow = bool(held) and len(kids) == args.n >= MANY                       # so many, and not all of them gone. Slow ones get their time
        say_test("they get %.0f s" % max(SETTLE, args.wait) if slow else word, held, kids, args.n, args.wait, why if not slow or "would not say" in why else "")
        if slow:
            time.sleep(max(0.0, SETTLE - args.wait))
            held, refused = _held(kids)
            word = "unsure" if refused else "LEAKING" if held else "healthy"
            print("          after %.0f s: %d of %d still held%s  ->  %s%s" % (max(SETTLE, args.wait), len(held), args.n, ", %d not known" % refused if refused else "", word, " (somebody was only slow to let go)" if word == "healthy" else ""))
        if args.json:
            print("JSON " + json.dumps({"test": word, "held": len(held), "n": args.n}))
        return {"healthy": 0, "LEAKING": 1}.get(word, 2)
    if args.command == "count":
        return cmd_count(args.json)
    if args.command == "who":
        return cmd_who()
    if args.command == "driver":
        return cmd_driver()
    if args.command == "alarm":
        return cmd_alarm(args)
    if args.command == "selftest":
        return cmd_selftest()
    return cmd_doctor(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except OSError as e:
        print("Windows refused something this tool needs, so there is no answer: %s" % e)
        sys.exit(2)
