#!/usr/bin/env python3
"""Run jdupes with its stdout going to a file, and report how much it has read.

usage: jdupes-run.py OUT_FILE JDUPES_ARG...

OUT_FILE receives jdupes's stdout (the results). On Windows, OUT_FILE + ".io"
is rewritten about four times a second with the number of bytes jdupes has read
so far, which the app turns into a progress bar. Exits with jdupes's exit code.
"""
import ctypes
import os
import subprocess
import sys
import time


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


def bytes_read(handle):
    """Bytes read by a process so far, or None if Windows will not say."""
    kernel32 = ctypes.windll.kernel32
    kernel32.GetProcessIoCounters.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel32.GetProcessIoCounters.restype = ctypes.c_int
    counters = IO_COUNTERS()
    if not kernel32.GetProcessIoCounters(handle, ctypes.byref(counters)):
        return None
    return counters.ReadTransferCount


def write_io(io_path, value):
    with open(io_path, "w") as f:
        f.write(str(value))


def main():
    out_path = sys.argv[1]
    command = sys.argv[2:]
    io_path = out_path + ".io"
    # stderr is left unset: it is the pseudo console, which jdupes needs for progress
    with open(out_path, "wb") as out:
        proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out)
        if os.name == "nt":
            while proc.poll() is None:
                value = bytes_read(proc._handle)
                if value is not None:
                    write_io(io_path, value)
                time.sleep(0.25)
        code = proc.wait()
        if os.name == "nt":  # final count, so even a short run leaves a reading
            value = bytes_read(proc._handle)
            if value is not None:
                write_io(io_path, value)
    sys.exit(code)


if __name__ == "__main__":
    main()
