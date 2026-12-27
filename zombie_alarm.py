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
            if born and _times(h)[0] == born:
                out.append((pid, _handles(h)))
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
    Returns ({program id: [dead threads of it that are kept, claims on those]}, ids that are off limits)."""
    programs, threads = live(), live_threads()          # programs and threads get their ids from one list
    kept, denied, i, end = {}, [], 8, max(max(programs), max(threads)) + REACH
    while i < end:
        if i not in programs and i not in threads:
            found = True
            h = k32.OpenThread(0x0800, False, i)        # THREAD_QUERY_LIMITED_INFORMATION
            if h:                                       # a dead THREAD that somebody keeps holds its program too
                row = kept.setdefault(k32.GetProcessIdOfThread(h), [0, 0])
                row[0] += 1
                row[1] += max(0, (_handles(h) or 1) - 1)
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


def kept_threads(pids):
    """{program id: [threads still on the books, claims on those threads]} for these dead programs.
    ALL their threads count, not only the first: one kept side thread is enough to keep a program."""
    return {p: row for p, row in _books()[0].items() if p in pids}


def leak_test(n=6, wait=3.0, keep=None):
    """Returns (verdict, still held, the test programs, why it is unsure)."""
    kids = _spawn(n, keep)
    time.sleep(wait)
    held, refused = _held(kids)
    if len(kids) < n:
        return "unsure", held, kids, "a test program was started and did not finish. Something is holding programs up"
    if refused:
        return "unsure", held, kids, "Windows would not say what became of %d of them" % refused
    if held and len(held) < n:
        return "unsure", held, kids, "some stayed and some went"
    return ("LEAKING" if held else "healthy"), held, kids, ""


def say_test(word, held, kids, n, wait, why):
    print("%s  started %d tiny programs, let them exit, waited %.0f s: %d still held, %d thrown away  ->  %s%s" % (
        time.strftime("%H:%M:%S"), n, wait, len(held), max(0, len(kids) - len(held)), word, (" (%s)" % why) if why else ""))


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
    denied = [p for p in denied if p not in b]
    # A program that closed a few seconds ago is still being cleaned up. That is not a zombie yet.
    t = time.time()
    settled = [d for d in dead if not (d["died"] and t - d["died"] < 5)]
    for d in settled:
        d["held_by"] = "program" if d["handles"] != 1 else ("thread" if d["pid"] in kept else "loose")
    return settled, denied, b, len(dead) - len(settled)


def cmd_count():
    dead, denied, now, fresh = dead_pile()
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
    return 0


# ----------------------------------------------------------------------------- program or driver?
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
ENOUGH = 0.25                       # fewer than this share left? Then luck can fool the naming, so nobody is named
TABLE = {"process": 0, "thread": 1, "both": 2}      # which of the three claims_by_owner() tables tells


def _hangs_on(held, kept):
    """What do these dead programs hang on? Looked at, not guessed from who gained handles."""
    n = float(len(held))
    if not held:
        return ""
    if any(hc is None for _, hc in held):
        return "mixed"
    by_handle = sum(1 for _, hc in held if hc > 1)
    by_thread = sum(1 for p, hc in held if hc == 1 and p in kept)
    bare = n - by_handle - by_thread                    # no handle on it and none on any of its threads
    if bare > 0.1 * n:
        return "reference" if bare >= 0.9 * n else "mixed"
    return "process" if by_handle >= 0.9 * n else "thread" if by_thread >= 0.9 * n else "both"


def _on(held, kept):
    """How many claims there really are on these dead programs: [on them, on their threads, both]."""
    a, b = sum(max(0, (hc or 1) - 1) for _, hc in held), sum(kept[p][1] for p, _ in held if p in kept)
    return [a, b, a + b]


def _suspects(looks, how, was_running, cleared=()):
    """Who gained the claims that are really there, batch after batch? One program, or two or three together.
    looks: what was seen before the test and after each batch, see look() in diagnose().

    The claims on ALL test programs are counted every time, so what the holder must have gained since the
    last look is known: that count now, minus that count then. (Minus, because a holder may let go of
    earlier ones meanwhile.) At most it gained the same again for each other program that came along.
    The batches differ in size on purpose: an unrelated program that happens to open handles at the same
    moment does not follow the sizes. A program that only just started brings handles to its own threads
    with it, so it had to be running before the test.
    The more programs in a group, the easier it adds up by luck. So two need three looks (and a
    fourth to settle it), three need five and a closer fit, and only a single program may be off once. Those rules come from tests/simulate.py.
    cleared: groups that fitted before and then turned out not to hold what is left. Not those again.
    Returns every smallest group that adds up, as [{program id: its share}]. One is an answer. More than
    one is not: then only more batches can tell."""
    i, limits, due = TABLE[how], [], 0.0
    for old, new in zip(looks, looks[1:]):
        limits.append([_limits(old, new, i, new["others"], how, share) for share in (0.1, 0.1, 0.05)])
        due += new["fresh"][i]
    gain = {}
    for p in {p for x in looks for p in x["claims"][i]}:
        if p in was_running:
            g = [new["claims"][i].get(p, 0) - old["claims"][i].get(p, 0) for old, new in zip(looks, looks[1:])]
            if sum(abs(x) for x in g) >= 0.1 * due:     # under a tenth is not told apart from noise
                gain[p] = g
    gain = dict(sorted(gain.items(), key=lambda kv: -sum(abs(x) for x in kv[1]))[:20])
    fits = []
    for size in [n for n in (1, 2, 3) if len(limits) >= (1, 3, 5)[n - 1]]:
        for them in itertools.combinations(gain, size):
            if frozenset(them) in cleared or any(set(f) <= set(them) for f in fits):    # a smaller group already explains it all
                continue
            off = sum(1 for b, need in enumerate(limits) if not need[size - 1][0] <= sum(gain[p][b] for p in them) <= need[size - 1][1])
            if off <= (1 if size == 1 and len(limits) > 3 else 0) and (size == 1 or all(_follows(gain[p], [x["fresh"][i] for x in looks[1:]]) for p in them)):
                fits.append(them)
    return [{p: sum(max(0, x) for x in gain[p]) / (due or 1.0) for p in them} for them in fits]


FOLLOWS = 0.35


def _follows(gain, sizes):
    """Did this program pick up more when the batch was bigger? Somebody who holds a share of the test programs
    does. Somebody who opens six handles every time, whatever the size, only happens to make a sum come out."""
    n, mg, ms = len(sizes), sum(gain) / float(len(gain)), sum(sizes) / float(len(sizes))
    spread = sum((s - ms) ** 2 for s in sizes)
    slope = sum((g - mg) * (s - ms) for g, s in zip(gain, sizes)) / spread if spread else 0
    return n > 0 and slope >= FOLLOWS * max(0.1, mg / ms if ms else 0)


def _in_step(looks, was_running):
    """No handle was found on the dead programs or their threads. Before a driver gets the blame: did some
    program pick up handles in step with every batch? Then it may hold threads that Windows would not show.
    In step: about the same number for each test program, every time, and not just "more"."""
    steps = [(old["claims"], new["claims"], new["new"]) for old, new in zip(looks, looks[1:]) if new["new"]]
    n, out = float(sum(size for _, _, size in steps)), []
    for p in was_running if n else ():
        for t in (0, 1):
            g = [new[t].get(p, 0) - old[t].get(p, 0) for old, new, _ in steps]
            each = sum(g) / n
            if p != 4 and each >= 0.3 and all(abs(x - each * size) <= 0.4 * each * size + 3 for x, (_, _, size) in zip(g, steps)):
                out.append(p)
    return out


def _limits(old, new, i, others, how, share=0.1):
    """Between how many and how many claims must the holder have gained from one look to the next?
    others: programs that started meanwhile and were not ours."""
    low, high = new["least"][i] - old["most"][i], new["most"][i] - old["least"][i]
    room = share * max(new["fresh"][i], abs(low), abs(high)) + 2
    each = new["all"][i] / max(1, new["there"])         # claims on one program, by the count
    return low - room, high + room + others * (1 if how == "process" else 1.5) * each


def _proc_records():
    """How many programs, running and dead, the kernel has a record of. None if Windows will not say."""
    try:
        return pool_tags().get(b"Proc")
    except OSError:
        return None


def diagnose(keep=None, earlier=()):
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
    earlier: the programs of the 3 second test just before. The holder has those too."""
    res = {"started": 0, "held": 0, "left": 0, "kind": "none", "how": "", "holders": [], "kids": [], "blind": False, "shared": False, "few": False, "why": ""}
    was_running, t_start = set(live()), time.time()
    kids, held, looks, fits, how, blind = res["kids"], [], [], [], "", False
    todo, cleared, t_last = list(BATCHES), set(), 0.0

    def unsure(why):
        res.update(kind="unsure", why=why, holders=[])
        return res

    def let_go_of(kind, holders=()):
        """The programs of this closer look are gone. Are those of the test before it gone, too?"""
        res.update(kind=kind, holders=list(holders))
        while True:
            first = len(_held(earlier)[0])
            if not first:
                return res
            if time.time() - t_start >= SETTLE * (1 if first > 2 else 2):       # one or two: give those more time
                res.update(kind="unclear", how="", few=True, left=first, holders=[], why="%d of the first %d test programs %s still held, and all the newer ones were let go. So it comes and goes" % (
                    first, len(earlier), "is" if first == 1 else "are"))
                return res
            time.sleep(1.0)

    def look(batch):
        """Count everything once: who has how many claims, how many there really are on every test program so
        far, on the new ones and on those of this closer look, and how many other programs came along."""
        nonlocal blind
        def count():
            now, _refused = _held(list(earlier) + kids)
            return now, kept_threads({p for p, _ in now})
        early, new, ours, records, tables = count(), {k[0] for k in batch}, {k[0] for k in kids}, _proc_records(), None
        try:
            tables = claims_by_owner()
        except OSError:
            blind = True
        now, kept = count()                             # somebody may be letting go this very moment: count twice
        least, most = ([f(x) for x in zip(_on(*early), _on(now, kept))] for f in (min, max))
        fresh, mine = [(p, hc) for p, hc in now if p in new], [(p, hc) for p, hc in now if p in ours]
        # No look at the kernel's own count? Then allow for the one helper each test program brings along.
        before = looks[-1] if looks else {"records": None}
        others = max(0, records - before["records"] - (len(now) - before["there"])) if records and before["records"] else len(fresh)
        looks.append({"claims": tables, "new": len(fresh), "least": least, "most": most, "all": _on(now, kept), "there": len(now), "fresh": _on(fresh, kept),
                      "mine": _on(mine, kept), "others": others, "records": records})
        return _hangs_on(mine, kept)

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
                return let_go_of("none")                # nothing is held at all
            held += still
            t_last = ended
            how = look(batch) or how
            if len(BATCHES) - len(todo) < 3 and how != "reference" and not blind:
                continue                                # two batches can fit an innocent program by luck
            fits = _suspects(looks, how, was_running, cleared) if how in TABLE and not blind else []
            if how == "reference" and not blind and _in_step(looks, was_running):
                continue                                # somebody may hold them after all. More batches tell
            if how == "reference" or blind or len(fits) == 1 and len(BATCHES) - len(todo) >= (3 if len(fits[0]) == 1 else 4):
                break                                   # settled. More batches only while it is not
        res.update(held=len(held), how=how, blind=blind)
        names = live()

        # Some programs let go late. Everybody gets SETTLE seconds, and what counts is who holds what THEN.
        while True:
            now, refused = _held(kids)
            if refused:
                return unsure("Windows would not say what became of %d test programs" % refused)
            if not now:
                return let_go_of("slow", [(0, p, names.get(p, "?")) for p in fits[0]] if len(fits) == 1 else [])
            if keep is not None or time.time() - t_last >= SETTLE * (1 if len(now) > 2 else 2):     # the newest ones get their time, too
                break
            time.sleep(1.0)
        how = look([])
        res.update(left=len(now), how=how, blind=blind)
        if len(now) < ENOUGH * len(kids):
            res.update(kind="unclear", few=True, why="only %d of %d stayed. That is a leak, but too few to tell a holder from somebody who opened a few handles by chance" % (len(now), len(kids)))
            return res
        if how == "reference" and blind:
            res.update(kind="unclear", why="there is no handle on them that Windows shows me. That points at a driver, but I could not make sure that no program holds them")
        elif how == "reference" and _in_step(looks, was_running):
            res.update(kind="unclear", why="there is no handle on them that Windows shows me, and still a program picked up handles in step with them")
        elif how == "reference":
            res.update(kind="driver")
        elif how not in TABLE or blind:
            res.update(kind="unclear")
        else:
            start, end, i = looks[0], looks[-1], TABLE[how]
            fresh = end["mine"][i]
            gone = max(0, start["most"][i] - (end["least"][i] - fresh))         # claims on the earlier ones that were let go
            low, high = _limits(start, dict(end, fresh=end["mine"]), i, sum(x["others"] for x in looks[1:]), how)
            calm = _limits(looks[-2], dict(end, fresh=end["mine"]), i, end["others"], how)      # nothing new was started while waiting
            low, high = low - len(looks), high + len(looks)                     # a holder opens and closes things of its own, too
            let_go = sum(x["fresh"][i] for x in looks) - fresh + gone           # claims that were there and are not any more
            good = {}
            for them in fits:
                has = {p: end["claims"][i].get(p, 0) - start["claims"][i].get(p, 0) for p in them}
                # whoever let go of theirs meanwhile is dropped from the group. What is left has to explain it all
                has = {p: n for p, n in has.items() if n > 0 and n + gone >= 0.7 * them[p] * fresh - 2}
                if sum(n for p, n in them.items() if p not in has) * sum(x["fresh"][i] for x in looks) > 2 * let_go + 2:
                    continue                            # it says somebody let go, and nobody did
                moved = sum(end["claims"][i].get(p, 0) - looks[-2]["claims"][i].get(p, 0) for p in them)
                if has and low <= sum(has.values()) <= high + gone and calm[0] <= moved <= calm[1]:
                    good[tuple(sorted(has))] = sorted(((n, p, names.get(p, "?")) for p, n in has.items()), reverse=True)
            good = list(good.values())
            if len(good) > 1 and all(len(has) == 1 for has in good):
                good = [sorted((has[0] for has in good), key=lambda h: abs(h[0] - fresh))[:4]]          # each fits alone: say so
            elif len(good) == 1:
                res["shared"] = len(good[0]) > 1
            if len(good) == 1 and all(p == 4 for _, p, _ in good[0]):
                res.update(kind="driver", how="handle", holders=good[0])
            elif len(good) == 1 and all(p != 4 for _, p, _ in good[0]):
                res.update(kind="program", holders=good[0])
            elif not todo:
                res.update(kind="unclear")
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

    def enough(p, c):                                   # a few off, for what changed between two looks
        return all(t.get(p, 0) >= 0.98 * c[k] - 1 for t, k in ((procs, "program"), (threads, "thread")))

    def rivals(p, c, strong=True):
        has = {q: procs.get(q, 0) + threads.get(q, 0) for q in set(procs) | set(threads) if q not in (4, p) and enough(q, c)}
        more = lambda q: c["program"] and procs.get(q, 0) > len(born) or c["thread"] and threads.get(q, 0) > running
        return sorted((q for q in has if more(q) or not strong), key=lambda q: has[q])

    by_parent = collections.defaultdict(collections.Counter)
    for d in dead:
        if d["held_by"] != "loose" and d["parent"] in born and born[d["parent"]] <= d["born"]:
            by_parent[d["parent"]][d["held_by"]] += 1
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
                 for p in set(procs) | set(threads) if p not in named and (enough(p, rest) or p in could)]
        maybe.sort(key=lambda m: m["count"])
    return out, sum(rest.values()), maybe


def say_hoarders(hs):
    for h in hs:
        print("   A HOARDER, most likely: %s [%d]. It started %d of them, and it holds enough claims to be keeping them all%s." % (
            h["name"], h["pid"], h["count"], {"thread": " (by their threads)", "both": " (some by their threads)"}.get(h["how"], "")))
        if h["rivals"]:
            print("   It comes first because it started them. But %d other program%s enough claims to be it, too: %s%s." % (
                len(h["rivals"]), " has" if len(h["rivals"]) == 1 else "s have", ", ".join(h["rivals"][:6]), " and more" if len(h["rivals"]) > 6 else ""))
    print("   Windows does not show which claim is on which program, so that is the best fit, not proof.")
    print("   The gentle fix: close or restart it, then run  python zombie_alarm.py count  again. If the pile is")
    print("   gone, that was the one. If it is not, that program is innocent.")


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
        print("   Nothing is leaking right now. What is on the books is the normal kind:  python zombie_alarm.py count")
    elif res["kind"] == "slow":
        print("   Something holds each closed program for some seconds and then lets go. That is slow, not a leak:")
        print("   new ones do not pile up because of it.")
        for g, pid, name in res["holders"][:1]:
            print("   It looks like %s [%d]." % (name, pid))
    elif res["kind"] == "program":
        if res["shared"]:
            print("   No single program holds them all. These share them, and together that is all of them:")
        elif len(res["holders"]) > 1:
            print("   ONE of these programs is holding them, and I cannot tell which. At least one of them is innocent:")
        for g, pid, name in res["holders"]:
            print("   %s: %s [%d] picked up %d new claims on %s in that time." % (
                "Maybe" if len(res["holders"]) > 1 and not res["shared"] else "A PROGRAM is holding them", name, pid, g, what))
        print("   The gentle fix: close or restart %s. Windows throws the whole pile away" % ("those programs, one at a time" if len(res["holders"]) > 1 else "that one program"))
        print("   the moment the holder closes. No reboot needed. If it comes back, that program has the bug.")
        if len(res["holders"]) > 1 and not res["shared"]:
            print("   After each one, run  python zombie_alarm.py check.  Healthy means that was the one.")
    elif res["kind"] == "unclear":
        print("   Something is holding %s, and I cannot tell who. I will not guess." % what)
        if res["why"]:
            print("   What I saw: %s." % res["why"])
        if res["blind"]:
            print("   Windows would not show me the list of open handles. An administrator prompt may help.")
        else:
            print("   It could be several programs with an uneven share, or a driver. Close programs one at a time and")
            print("   run  python zombie_alarm.py check  after each. When it turns healthy, that was the one.")
        print("   System Informer, run as administrator, can show every handle on a dead program.")
    elif res["how"] == "handle":
        print("   The handles on them sit in Windows' own System process [4]. No app lives there: a DRIVER")
        print("   opened them and never closed them. Closing apps will not help. Next:  python zombie_alarm.py driver")
    else:
        print("   NO program has a claim on them: no handle on them, and none on any of their threads. Only a DRIVER,")
        print("   or Windows itself, can hold a dead program that way.")
        print("   Closing apps will not help. Next:  python zombie_alarm.py driver")


def say_pile(dead, hs, others, maybe):
    """What is on the books when the test itself is healthy. Returns the exit code."""
    bare = sum(1 for d in dead if d["held_by"] == "loose")
    if hs:
        print("   No system wide leak. But %d dead programs are on the books, and here is why:" % len(dead))
        say_hoarders(hs)
    if others >= 100:
        print("   %d %sdead programs are held by somebody, and I cannot prove who. New ones are thrown away as they should be." % (others, "more " if hs else ""))
        if maybe:
            print("   %d running program%s enough claims to be it. The closest fit first:" % (len(maybe), " holds" if len(maybe) == 1 else "s hold"))
            for m in maybe[:8]:
                print("      %s [%d]" % (m["name"], m["pid"]))
            if len(maybe) > 8:
                print("      and %d more" % (len(maybe) - 8))
        if any(m["pid"] == 4 for m in maybe):
            print("   System [4] is Windows itself. It holds thousands on a healthy PC, too, so it proves nothing. If it is")
            print("   System, a driver left these behind, and there is nothing to close.")
        print("   It can also be several programs together. If you close the right one, its share goes at once:")
        print("   python zombie_alarm.py count.  A restart clears them all. If they come back after it, run this again.")
    if bare >= 100:
        print("   %d dead programs have no handle on them that Windows shows me, and new ones are thrown away as they" % bare)
        print("   should be. Most likely they are left over from a driver leak that has stopped. They go at the next restart.")
    if not hs and others < 100 and bare < 100:
        print("   Healthy. %d dead programs are on the books right now, which is normal in small numbers." % len(dead))
    return 1 if hs or others >= 100 else 0


def cmd_who():
    dead, denied, _, _fresh = dead_pile()
    bare = sum(1 for d in dead if d["held_by"] == "loose")
    print("%s  %d dead programs on the books: handles hold %d, no handle at all on %d (+%d off limits)" % (
        time.strftime("%H:%M:%S"), len(dead), len(dead) - bare, bare, len(denied)))
    res = diagnose()
    say_diagnosis(res)
    if res["kind"] in ("none", "slow"):
        return say_pile(dead, *piles(dead))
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
                     "tags": [t for t in extra_tags if t in data]})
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
        word, held, kids, why = leak_test()
        say_test(word, held, kids, 6, 3.0, why)
        if word == "unsure" and not held:
            print("   No clear answer, so no driver is accused. Try again in a minute.")
            return 2
        if held:
            res = diagnose(earlier=kids)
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
    # A tag whose text sits inside one of Windows' own files is Windows' own memory. It comes along
    # with a dead program and points at nobody. Only a tag that no Windows file carries can blame a driver.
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
            print("   Nothing a driver made was left behind: this one keeps the claim and leaves no memory of its own.")
            print("   So there is no fingerprint to rank by. The list below is every driver that could do it.")
    wanted = {TAG_MAKERS[t][0] for t in tags if t in TAG_MAKERS}
    suspects = []
    for r in rows:
        if "microsoft" in r["company"].lower():
            continue
        why = []
        if any(n in r["imports"] for n in WATCHES_STARTS):
            why.append("it is told about every program that starts")
        if "PsLookupProcessByProcessId" in r["imports"]:
            why.append("it looks programs up by id (which takes a claim it must give back)")
        hit = sorted(wanted & set(r["imports"]))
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
        print("drivers for this PC, restart, and run  python zombie_alarm.py check  again.")
        return 1
    if any(x[3] for x in suspects):
        print("\nWHAT TO DO: start with the TOP SUSPECT.")
    else:
        print("\nWHAT TO DO: nothing points at one of these. Go down the list, one at a time.")
    print("   1. Look for a newer driver first, install it, and run  python zombie_alarm.py check")
    print("   2. No newer one, or no change? If nothing you use depends on its device (a graphics chip with no")
    print("      monitor on it, a gadget you unplugged), disable that device in Device Manager and check again.")
    print("      Never disable what your screen, your disks or your network run on.")
    print("If the answer flips to healthy, you found it: tell its maker. If not, switch the device back on and")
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
    word, held, kids, why = leak_test(6, 3.0)
    if word == "LEAKING":                       # one reading proves nothing: look twice
        time.sleep(5.0)
        word, held, more, why = leak_test(6, 3.0)
        kids += more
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
        res = diagnose(earlier=kids)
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
                           "program": ("ONE of these programs is holding them, and I could not tell which: %s. Close or restart one, then test again." if one_of
                                       else "A PROGRAM is holding them: %s. Closing or restarting it frees them.") % who,
                           "unclear": "Something is holding them, and I could not tell what."}[kind])
    dead, _denied, _now, _fresh = dead_pile()
    if len(dead) >= 1000:
        hs, others, _maybe = piles(dead, floor=1000)
        big = {h["pid"] for h in hs}
        if big or others >= 1000:               # look twice here too
            time.sleep(5.0)
            dead, _denied, _now, _fresh = dead_pile()
            hs, others, _maybe = piles(dead, floor=1000)
            again = [h for h in hs if h["pid"] in big]
            if again:
                h = again[0]
                return tell("hoard", "HOARDER, most likely %s [%d]: %d dead programs" % (h["name"], h["pid"], h["count"]),
                            "%d closed programs are still on Windows' books. %s started them, and it is most likely the one keeping them.\n\n"
                            "The PC will get slower for as long as it runs.\n\n"
                            "Closing or restarting it should free them at once." % (h["count"], h["name"]))
            if others >= 1000:
                return tell("pile", "A PILE: %d dead programs, held by something I cannot name" % others,
                            "%d closed programs are still on Windows' books, and something keeps them. I could not tell what.\n\n"
                            "New ones are thrown away as they should be. A restart clears the pile." % others)
    if word in ("slow", "none"):
        return 0
    log("%s (%d of 6 still held, %d dead programs on the books)%s" % (word, len(held), len(dead), (": " + why) if why else ""))
    return 0 if word == "healthy" else 2


# ----------------------------------------------------------------------------- doctor and selftest
def cmd_doctor(args):
    word, held, kids, why = leak_test(args.n, args.wait)
    say_test(word, held, kids, args.n, args.wait, why)
    out = {"test": word, "held": len(held), "n": args.n, "kind": "none", "how": "", "culprits": []}
    if word == "healthy":
        dead, denied, _, _fresh = dead_pile()
        out["pile"] = len(dead)
        hs, others, maybe = piles(dead)
        if hs:
            out.update(kind="hoarder", how=hs[0]["how"], culprits=hs)
        elif others >= 100:
            out.update(kind="unclear", how="pile", maybe=maybe)
        code = say_pile(dead, hs, others, maybe)
    elif not held:
        print("   No clear answer. Try again in a minute.")
        code = 2
    else:
        print("   Making sure, and finding out who (up to a minute)...")
        res = diagnose(earlier=kids)
        say_diagnosis(res)
        out.update(kind=res["kind"], how=res["how"], shared=res["shared"], culprits=[{"pid": p, "name": n, "count": g} for g, p, n in res["holders"]], left=res["left"], why=res["why"])
        if res["kind"] == "driver" and not args.quick:
            print()
            cmd_driver(known=True, info=out)
        code = {"none": 2, "unsure": 2, "slow": 0}.get(res["kind"], 1)
        if res["kind"] in ("none", "slow"):             # new ones are fine. And the old ones?
            dead = dead_pile()[0]
            hs, others, maybe = piles(dead)
            out.update(pile=len(dead), hoarders=hs)
            if hs or others >= 100:
                code = say_pile(dead, hs, others, maybe)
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
    word, held, kids, _why = leak_test(6, 1.0, keep)
    step("the 3 second test sees it", word == "LEAKING", "%d of 6 still held -> %s" % (len(held), word))
    res = diagnose(keep, kids)
    me = os.getpid()
    named = [p for _, p, _ in res["holders"]]
    step("it says PROGRAM, not driver", res["kind"] == "program", "kind = %s" % res["kind"])
    step("it names the culprit", me in named, "named %s, and this script is [%d]" % (", ".join("%s [%d]" % (n, p) for _, p, n in res["holders"]) or "nobody", me))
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
    left, _refused = _held(all_kids)
    step("letting go frees them at once", not left, "%d of %d still held after this script let go" % (len(left), len(all_kids)))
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
    ap.add_argument("--json", action="store_true", help="doctor and check: also print the verdict as one JSON line")
    ap.add_argument("--quick", action="store_true", help="doctor: skip the 15 second driver hunt")
    args = ap.parse_args()
    if not 1 <= args.n <= 500 or not 0.5 <= args.wait <= 60:
        ap.error("-n must be 1 to 500 and --wait 0.5 to 60")
    k32.SetPriorityClass(k32.GetCurrentProcess(), 0x40)         # idle priority: never compete with a game
    if args.command == "check":
        word, held, kids, why = leak_test(args.n, args.wait)
        say_test(word, held, kids, args.n, args.wait, why)
        if args.json:
            print("JSON " + json.dumps({"test": word, "held": len(held), "n": args.n}))
        return {"healthy": 0, "LEAKING": 1}.get(word, 2)
    if args.command == "count":
        return cmd_count()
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
