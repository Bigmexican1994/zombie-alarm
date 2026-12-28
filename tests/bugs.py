"""Planted bugs for testing zombie_alarm.py.

Each one is a small program that makes Windows keep dead programs, the way real buggy software
does. Everything they hold is thrown away the moment the bug program itself exits. Nothing here
needs admin or changes any setting. The own-* ones only touch their own tiny `cmd /d /c exit`
programs. The watch-*, slow-watch and half-slow ones stand in for a leaky monitor, so while they run they keep
the weakest kind of handle there is on EVERY cmd.exe that starts on the PC, yours included.

    python bugs.py own-proc 300        start 300 children and keep a handle to each one
                                       (the classic: forgetting to close what CreateProcess gave you)
    python bugs.py own-thread 300      start 300 children, close the process handle, keep the THREAD handle
                                       (the sneaky one: no handle on the dead program itself)
    python bugs.py watch-proc 1.0      grab a handle to every new cmd.exe anywhere on the PC
                                       (a leaky "monitor" or overlay: a system wide leak made by a program)
    python bugs.py watch-thread 1.0    same, but grab its first thread instead
    python bugs.py watch-side 1.0      same, but grab only its OTHER threads, never the first one
    python bugs.py own-mixed 300       own-proc and own-thread at once, turn by turn
    python bugs.py watch-proc 1/2      grab only the first half, by id. Run 2/2 as well and two
                                       programs share one leak (watch-thread can do this too)

    python bugs.py slow-watch 10       NOT a leak: grabs every new cmd.exe, lets each go after 10 s
    python bugs.py half-slow 0.4       grabs every new cmd.exe, lets go of most after 10 s, and keeps
                                       this share for good
    python bugs.py innocent-parent 300 a program starts 300 children and lets go of them properly, but
                                       THIS script keeps them. The parent must never be blamed

    python bugs.py flock 20            innocent, too, as long as somebody else holds the test programs: starts 20
                                       programs of its own every 20 seconds, and keeps those, with one handle on
                                       each or with two (it flips a coin when it starts)

    python bugs.py bystander 40        NOT a bug: an innocent, busy program. It opens bursts of up to 40
                                       handles to itself and to its own thread at random moments and
                                       closes them again. It holds no dead program and must never be blamed.

The number after watch-* is the share of new programs it grabs: 1.0 = all, 0.5 = a coin flip each.
Prints "ARMED <its own id>" once the bug is in place, then sits there until it is killed.
"""
import ctypes
import os
import random
import struct
import subprocess
import sys
import time
from ctypes import wintypes

ntdll = ctypes.WinDLL("ntdll")
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
NtQSI = ntdll.NtQuerySystemInformation
NtQSI.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
NtQSI.restype = ctypes.c_ulong
k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.OpenProcess.restype = wintypes.HANDLE
k32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.OpenThread.restype = wintypes.HANDLE
k32.CloseHandle.argtypes = [wintypes.HANDLE]
k32.GetCurrentProcess.restype = wintypes.HANDLE
k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
NextThread = ntdll.NtGetNextThread
NextThread.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.DWORD, wintypes.ULONG, wintypes.ULONG, ctypes.POINTER(wintypes.HANDLE)]
NextThread.restype = ctypes.c_ulong
k32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
CMD = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "cmd.exe")
NO_WINDOW = 0x08000000
KEPT = []                       # the leak: everything in here is never closed (slow-watch and half-slow: later)
FOR_GOOD = []                   # the same, for the ones that are kept no matter what


def armed():
    print("ARMED %d" % os.getpid(), flush=True)
    while True:
        time.sleep(3600)


def own_proc(n):
    for _ in range(n):
        p = subprocess.Popen([CMD, "/d", "/c", "exit"], creationflags=NO_WINDOW,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        p.wait()
        KEPT.append(p)          # the Popen object keeps the process handle open
    armed()


def flock(n):
    """n new children every 20 seconds, all kept. Whoever only counts new claims takes this one for the culprit."""
    import _winapi
    said, me, two = False, _winapi.GetCurrentProcess(), random.random() < 0.5
    while True:
        new = [subprocess.Popen([CMD, "/d", "/c", "exit"], creationflags=NO_WINDOW,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(n)]
        KEPT.extend(new)
        if two:
            KEPT.extend(_winapi.DuplicateHandle(me, int(p._handle), me, 0, False, 2) for p in new)          # 2: the same rights
        if not said:
            print("ARMED %d" % os.getpid(), flush=True)
            said = True
        time.sleep(20)


def own_thread(n):
    import _winapi
    for _ in range(n):
        hp, ht, _pid, _tid = _winapi.CreateProcess(CMD, "cmd.exe /d /c exit", None, None, False, NO_WINDOW,
                                                   None, None, subprocess.STARTUPINFO())
        _winapi.WaitForSingleObject(hp, 0xFFFFFFFF)
        _winapi.CloseHandle(hp)                 # the process handle is closed properly...
        KEPT.append(ht)                         # ...but the thread handle is forgotten
    armed()


def own_mixed(n):
    import _winapi
    for i in range(n):
        hp, ht, _pid, _tid = _winapi.CreateProcess(CMD, "cmd.exe /d /c exit", None, None, False, NO_WINDOW,
                                                   None, None, subprocess.STARTUPINFO())
        _winapi.WaitForSingleObject(hp, 0xFFFFFFFF)
        _winapi.CloseHandle(ht if i % 2 else hp)
        KEPT.append(hp if i % 2 else ht)
    armed()


def innocent_parent(n):
    """The parent is a second copy of this file. It starts a child, tells us its id, waits until we have
    our claim on it, and then lets go of it the way a correct program does."""
    par = subprocess.Popen([sys.executable, os.path.abspath(__file__), "_parent", str(n)], stdin=subprocess.PIPE,
                           stdout=subprocess.PIPE, text=True, creationflags=NO_WINDOW)
    for _ in range(n):
        h = k32.OpenProcess(0x1000, False, int(par.stdout.readline()))
        if not h:
            raise ctypes.WinError(ctypes.get_last_error())
        KEPT.append(h)
        par.stdin.write("got it\n")
        par.stdin.flush()
    KEPT.append(par)
    armed()


def _parent(n):
    import _winapi
    for _ in range(n):
        hp, ht, pid, _tid = _winapi.CreateProcess(CMD, "cmd.exe /d /c exit", None, None, False, NO_WINDOW,
                                                  None, None, subprocess.STARTUPINFO())
        _winapi.CloseHandle(ht)
        _winapi.WaitForSingleObject(hp, 0xFFFFFFFF)
        print(pid, flush=True)
        sys.stdin.readline()
        _winapi.CloseHandle(hp)
    sys.stdin.read()            # ends when the script that started us ends


def is_python(buf, off):
    ln, ptr = struct.unpack_from("<H", buf, off + 56)[0], struct.unpack_from("<Q", buf, off + 64)[0]
    return bool(ptr and ln) and ctypes.wstring_at(ptr, ln // 2).lower() in ("python.exe", "pythonw.exe")


def side_threads(pid):
    """Stay on this one program until it exits and keep every thread it has except the first. They turn up a
    moment after the program does, and the whole program only lives for some 20 ms, so this has to be quick.
    Because it stays, watch() only sends it programs that a python.exe started: sitting on somebody else's
    long lived cmd.exe would make it miss the test programs, and then the test would be the thing that is broken."""
    hp = k32.OpenProcess(0x1400, False, pid)                    # may ask about it, and about its threads
    if not hp:
        return
    code, last, first, h = wintypes.DWORD(259), None, None, wintypes.HANDLE(0)
    end = time.monotonic() + 1.0                # another Python can start a long command, or one that exits with 259
    while time.monotonic() < end:
        st = NextThread(hp, last, 0x0800, 0, 0, ctypes.byref(h))
        if st == 0:
            if first is None:
                first = h.value
            else:
                FOR_GOOD.append(h.value)
            last = h.value
        else:                                                   # no more threads for now. Is it still alive?
            k32.GetExitCodeProcess(hp, ctypes.byref(code))
            if code.value != 259 or st != 0x8000001A:
                break
    if first:
        k32.CloseHandle(first)
    k32.CloseHandle(hp)


def watch(what, share, part=0, parts=1, hold=0.0, keep=0.0):
    """Poll the list of running programs as fast as possible and grab each NEW cmd.exe.
    what: proc (the program), thread (its first thread) or side (all its other threads).
    hold: let go again after so many seconds, except for the share called keep."""
    small = (os.cpu_count() or 1) < 6
    if small:                                                   # two of these would eat a small machine whole, and then
        ctypes.WinDLL("winmm").timeBeginPeriod(1)               # nothing else gets a turn: look 1,000 times a second
    else:
        k32.SetPriorityClass(k32.GetCurrentProcess(), 0x8000)   # above normal and flat out, so it rarely misses one
    size = 0x800000
    buf = ctypes.create_string_buffer(size)
    need = ctypes.c_ulong(0)

    def snap():
        nonlocal size, buf
        while True:
            st = NtQSI(5, buf, size, ctypes.byref(need))
            if st == 0:
                return
            if st != 0xC0000004 or size > 0x10000000:           # only "too small" is worth another try
                sys.exit("bugs.py: Windows refused the list of programs (0x%08X)" % st)
            size = max(need.value, size) + 0x100000
            buf = ctypes.create_string_buffer(size)

    # Check the layout assumption on ourselves first: the thread list starts 256 bytes into an entry.
    snap()
    off, me, ok = 0, os.getpid(), False
    while True:
        nxt = struct.unpack_from("<L", buf, off)[0]
        if struct.unpack_from("<Q", buf, off + 80)[0] == me:
            ok = struct.unpack_from("<Q", buf, off + 256 + 40)[0] == me
        if not nxt:
            break
        off += nxt
    if not ok:
        sys.exit("bugs.py: this Windows lays out its process list differently; watch-* cannot run here")

    seen, first, pythons = set(), True, set()
    while True:
        if small:
            time.sleep(0.001)
        snap()
        cur, off = set(), 0
        while True:
            nxt, nthr = struct.unpack_from("<LL", buf, off)
            pid = struct.unpack_from("<Q", buf, off + 80)[0]
            cur.add(pid)
            if what == "side":
                pythons |= {pid} if is_python(buf, off) else set()
            if not first and pid not in seen:
                ln = struct.unpack_from("<H", buf, off + 56)[0]
                ptr = struct.unpack_from("<Q", buf, off + 64)[0]
                name = ctypes.wstring_at(ptr, ln // 2) if ptr and ln else ""
                if what == "side":
                    if name.lower() == "cmd.exe" and struct.unpack_from("<Q", buf, off + 88)[0] in pythons:
                        side_threads(pid)
                elif name.lower() == "cmd.exe" and (pid >> 2) % parts == part and random.random() < share:
                    if what == "proc":
                        h = k32.OpenProcess(0x1000, False, pid)
                    else:
                        h = k32.OpenThread(0x0800, False, struct.unpack_from("<Q", buf, off + 256 + 48)[0]) if nthr else None
                    if h and random.random() < keep:
                        FOR_GOOD.append(h)
                    elif h:
                        KEPT.append((h, time.time()))
            if not nxt:
                break
            off += nxt
        seen = cur
        while hold and KEPT and time.time() - KEPT[0][1] > hold:
            k32.CloseHandle(KEPT.pop(0)[0])
        if first:
            first = False
            print("ARMED %d" % os.getpid(), flush=True)


def bystander(most):
    """Innocent noise. A real trial went wrong because an unrelated svchost opened 37 thread handles
    at the wrong moment; this does that on purpose, over and over."""
    me, tid = os.getpid(), k32.GetCurrentThreadId()
    print("ARMED %d" % me, flush=True)
    while True:
        hs = []
        for _ in range(random.randint(most // 4, most)):
            hs.append(k32.OpenThread(0x0800, False, tid))
            hs.append(k32.OpenProcess(0x1000, False, me))
        time.sleep(random.uniform(0.5, 5.0))
        for h in hs:
            k32.CloseHandle(h)
        time.sleep(random.uniform(0.2, 2.5))


if __name__ == "__main__":
    mode, arg = sys.argv[1], sys.argv[2]
    if mode == "own-proc":
        own_proc(int(arg))
    elif mode == "flock":
        flock(int(arg))
    elif mode == "own-thread":
        own_thread(int(arg))
    elif mode == "bystander":
        bystander(int(arg))
    elif mode == "own-mixed":
        own_mixed(int(arg))
    elif mode == "innocent-parent":
        innocent_parent(int(arg))
    elif mode == "_parent":
        _parent(int(arg))
    elif mode == "slow-watch":
        watch("proc", 1.0, hold=float(arg))
    elif mode == "half-slow":
        watch("proc", 1.0, hold=10.0, keep=float(arg))
    elif mode == "watch-side":
        watch("side", 1.0)
    elif mode in ("watch-proc", "watch-thread"):
        if "/" in arg:
            i, of = arg.split("/")
            watch(mode.split("-")[1], 1.0, int(i) - 1, int(of))
        else:
            watch(mode.split("-")[1], float(arg))
    else:
        sys.exit(__doc__)
