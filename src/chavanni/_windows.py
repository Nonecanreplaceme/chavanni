"""Stand-ins for the Unix-only modules and constants Chavanni uses. Experimental.

Differences from Unix:
- Files are not tightened to owner-only; they rely on the user-profile ACLs.
- Child memory/CPU limits use a Job Object. File-size limits are not enforced.
"""

import ctypes
import msvcrt
import os
import signal
import sys
import time
import types
from ctypes import wintypes as w

k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class _Overlapped(ctypes.Structure):
    _fields_ = [("Internal", ctypes.c_void_p), ("InternalHigh", ctypes.c_void_p),
                ("Offset", w.DWORD), ("OffsetHigh", w.DWORD), ("hEvent", w.HANDLE)]


k32.LockFileEx.argtypes = [w.HANDLE, w.DWORD, w.DWORD, w.DWORD, w.DWORD, ctypes.POINTER(_Overlapped)]
k32.UnlockFileEx.argtypes = [w.HANDLE, w.DWORD, w.DWORD, w.DWORD, ctypes.POINTER(_Overlapped)]
LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = 1, 2, 4, 8


def _region():
    # Windows locks are mandatory, so lock one byte far past any real data.
    return _Overlapped(OffsetHigh=0x7FFFFFFF)


def flock(file, operation):
    fd = file if isinstance(file, int) else file.fileno()
    handle = msvcrt.get_osfhandle(fd)
    # LockFileEx cannot convert a lock in place, so drop any held one first.
    while k32.UnlockFileEx(handle, 0, 1, 0, ctypes.byref(_region())):
        pass
    if operation & LOCK_UN:
        return
    flags = 2 if operation & LOCK_EX else 0
    while not k32.LockFileEx(handle, flags | 1, 0, 1, 0, ctypes.byref(_region())):
        if operation & LOCK_NB:
            raise BlockingIOError(11, "lock is held by another process")
        time.sleep(0.05)


class _Basic(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", w.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]


class _Extended(ctypes.Structure):
    _fields_ = [("Basic", _Basic), ("Io", ctypes.c_uint64 * 6),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


k32.CreateJobObjectW.restype = w.HANDLE
k32.GetCurrentProcess.restype = w.HANDLE
k32.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
k32.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
k32.QueryInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.c_void_p]

RLIMIT_AS, RLIMIT_CPU, RLIM_INFINITY, RUSAGE_SELF = 1, 2, -1, 0
_info = _Extended()
_job = None


def getrlimit(_which):
    return (RLIM_INFINITY, RLIM_INFINITY)


def setrlimit(which, limits):
    global _job
    soft = int(limits[0])
    if which == RLIMIT_AS:
        _info.ProcessMemoryLimit = soft
        _info.Basic.LimitFlags |= 0x100
    elif which == RLIMIT_CPU:
        _info.Basic.PerProcessUserTimeLimit = soft * 10_000_000
        _info.Basic.LimitFlags |= 0x2
    else:
        raise ValueError("unsupported limit")
    first = _job is None
    job = _job or k32.CreateJobObjectW(None, None)
    if not k32.SetInformationJobObject(job, 9, ctypes.byref(_info), ctypes.sizeof(_info)):
        raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")
    if first and not k32.AssignProcessToJobObject(job, k32.GetCurrentProcess()):
        raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject failed")
    _job = job


def getrusage(_who):
    # Callers expect KiB, as on Linux.
    out = _Extended()
    if _job:
        k32.QueryInformationJobObject(_job, 9, ctypes.byref(out), ctypes.sizeof(out), None)
    return types.SimpleNamespace(ru_maxrss=out.PeakProcessMemoryUsed // 1024)


def install():
    this = sys.modules[__name__]
    sys.modules.setdefault("fcntl", this)
    fake = types.ModuleType("resource")
    for name in ("RLIMIT_AS", "RLIMIT_CPU", "RLIM_INFINITY", "RUSAGE_SELF",
                 "getrlimit", "setrlimit", "getrusage"):
        setattr(fake, name, getattr(this, name))
    sys.modules.setdefault("resource", fake)
    for target, name, value in ((os, "O_NOFOLLOW", 0), (os, "geteuid", lambda: 0),
                                (os, "getuid", lambda: 0), (os, "fchmod", lambda fd, mode: None),
                                (signal, "SIGXCPU", 24), (signal, "SIGXFSZ", 25)):
        if not hasattr(target, name):
            setattr(target, name, value)
