"""Single GUI window guard, independent of the execution lock.

A named kernel mutex (Windows) or a lock file under the system temp
directory (POSIX) admits exactly one GachaOps graphical window,
regardless of data directory. The scope is stated as it really is: the
Windows mutex is machine-global (Global\\), while the POSIX lock file
lives in a per-user directory (gachaops-window-<uid>, created 0700), so
the guard holds per machine on Windows and per user on Linux and macOS —
a shared 0600 lock file would stay unopenable for the next user after
the first window exits, and the failed open would read as "already
running", locking that user out of their own window. Unlike the
execution lock, abandoned ownership is taken over: a crashed prior
window must never keep the next launch from opening. The guard is held
in the GUI process from before the window's startup gate until process
exit; automation launches (--smoke-test, layout previews) never take
it, and command-line/worker processes are never touched by it.
"""
import ctypes
import errno
import hashlib
import os
import time
from ctypes import wintypes as w
from pathlib import Path
import tempfile

# Overridable in tests: patch this name so a test never touches the
# product's guard while the user has GachaOps open.
GUARD_NAME = 'GachaOps.Window.v1'
# Elevation handoff: the old window closes itself right after launching the
# elevated replacement, but may not have exited yet. Wait — bounded — for
# the guard to be released instead of refusing the takeover.
HANDOFF_WAIT_SECONDS = 10.0
POLL_INTERVAL_SECONDS = 0.2
# A just-acquired guard may belong to a window that has not appeared yet
# (double-clicking twice in quick succession); wait on the same scale as
# the elevation handoff before telling the user to switch manually, and
# stay silent while waiting.


def posix_lock_path(name):
    """The per-user lock file path for a guard name on POSIX.

    The file lives under tempfile.gettempdir() inside a per-user
    directory gachaops-window-<uid> (created 0700; no subdirectory where
    os.getuid() does not exist). The file name itself stays derived from
    the guard name. Tests use this helper to compute the same path.
    """
    digest = hashlib.sha256(name.encode()).hexdigest()
    parent = Path(tempfile.gettempdir())
    getuid = getattr(os, 'getuid', None)
    if getuid is not None:
        parent = parent / ('gachaops-window-' + str(getuid()))
    return parent / ('gachaops-window-' + digest + '.lock')


class WindowGuard:
    """Guard held for the lifetime of one GUI window: a machine-global
    named mutex on Windows, a per-user lock file on Linux and macOS.

    Windows: a named mutex whose abandoned ownership is taken over — a
    crashed prior window is exactly the case the next launch must recover
    from. POSIX: a non-blocking flock on a lock file named after the guard
    inside the per-user lock directory; the OS releases it when the holder
    dies, which is the same contract.
    """

    def __init__(self, name=GUARD_NAME):
        self.name = name
        self.handle = None
        self.api = None
        self.stream = None
        # The raw WaitForSingleObject result of the last acquisition (None
        # on POSIX and before the first acquire). Recorded so a test can
        # assert the abandoned takeover without making its own raw wait —
        # which would hand ownership to the waiting thread and let a guard
        # that refuses WAIT_ABANDONED slip through same-thread reentrancy.
        self.wait_result = None

    def acquire(self):
        """Take the guard without waiting; False when it is held elsewhere."""
        if os.name == 'nt':
            self.api = ctypes.WinDLL('kernel32', use_last_error=True)
            signatures = {
                'CreateMutexW': ([ctypes.c_void_p, w.BOOL, w.LPCWSTR], w.HANDLE),
                'WaitForSingleObject': ([w.HANDLE, w.DWORD], w.DWORD),
                'ReleaseMutex': ([w.HANDLE], w.BOOL),
                'CloseHandle': ([w.HANDLE], w.BOOL),
            }
            for key, (arguments, result) in signatures.items():
                getattr(self.api, key).argtypes = arguments
                getattr(self.api, key).restype = result
            self.handle = self.api.CreateMutexW(None, False, 'Global\\' + self.name)
            if not self.handle:
                self.wait_result = None
                return False
            result = self.api.WaitForSingleObject(self.handle, 0)
            self.wait_result = result
            # WAIT_OBJECT_0 or WAIT_ABANDONED: owned. Abandoned means the
            # previous window died holding it — exactly the case a relaunch
            # must recover from, so it is taken over, unlike the execution
            # lock which fails closed.
            return result in (0, 0x80)
        self.wait_result = None
        import fcntl
        path = posix_lock_path(self.name)
        if path.parent.is_symlink():
            # A planted symlink at the per-user directory would redirect
            # the lock file entirely: refuse instead of following it.
            return False
        try:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        except OSError:
            # Creating the directory can fail in more ways than missing
            # permission: a planted plain file at the path makes mkdir
            # raise FileExistsError, and a read-only or full volume fails
            # too. This runs before the GUI's error handling exists, so
            # any of them must read as not acquired, never escape.
            return False
        flags = os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0)
        try:
            self.stream = os.fdopen(os.open(path, flags, 0o600), 'r+')
        except OSError as error:
            # The lock file is ours alone (per-user directory), so a
            # PermissionError here is no longer another user's file; what
            # remains is hostile or broken state — a planted symlink trips
            # O_NOFOLLOW (ELOOP), racing cleanup or a failing volume raises
            # the rest. None of that is our own window holding the guard,
            # so it reads as "not acquired" instead of raising.
            if isinstance(error, PermissionError) or error.errno == errno.ELOOP:
                return False
            raise
        try:
            fcntl.flock(self.stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                self.stream.close()
                self.stream = None
                return False
            raise
        return True

    def release(self):
        if self.handle and self.api:
            self.api.ReleaseMutex(self.handle)
            self.api.CloseHandle(self.handle)
            self.handle = None
        if self.stream:
            self.stream.close()
            self.stream = None


def acquire_gui_guard(name=None, wait_seconds=0.0):
    """Take the window guard (machine-wide on Windows, per-user on Linux
    and macOS).

    Returns the acquired guard, or None when the platform's scope already
    has a window. With wait_seconds above zero (the elevation handoff) it
    polls for the retiring window to release for up to that long before
    giving up. The name resolves at call time so tests can patch
    GUARD_NAME.
    """
    if name is None:
        name = GUARD_NAME
    guard = WindowGuard(name)
    deadline = time.monotonic() + max(0.0, wait_seconds)
    while True:
        if guard.acquire():
            return guard
        if time.monotonic() >= deadline:
            guard.release()
            return None
        guard.release()
        time.sleep(POLL_INTERVAL_SECONDS)
        guard = WindowGuard(name)
