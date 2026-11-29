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


def diagnose(diag_path, probe_path):
    """TEMPORARY: record what stderr is in this process and in a child started the
    same way as jdupes (stderr inherited, stdout and stdin not redirected to it)."""
    lines = ["helper isatty(2)=%s" % os.isatty(2)]
    if os.name == "nt":
        import msvcrt
        handle = msvcrt.get_osfhandle(2)
        lines.append("helper handle2=%s GetFileType=%s" % (
            handle, ctypes.windll.kernel32.GetFileType(ctypes.c_void_p(handle))))
    code = "import os,sys; open(sys.argv[1],'w').write('child isatty(2)=%s' % os.isatty(2))"
    subprocess.run([sys.executable, "-c", code, probe_path],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    try:
        with open(probe_path) as f:
            lines.append(f.read())
    except OSError:
        lines.append("child probe did not run")
    try:  # the same child, with stderr set to CONOUT$
        conout = open("CONOUT$", "r+b", buffering=0)
        subprocess.run([sys.executable, "-c", code, probe_path + "2"],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=conout)
        conout.close()
        with open(probe_path + "2") as f:
            lines.append("CONOUT$ " + f.read())
    except Exception as exc:  # diagnostic only
        lines.append("CONOUT$ probe failed: %r" % (exc,))
    with open(diag_path, "w") as f:
        f.write("\n".join(lines))


def main():
    out_path = sys.argv[1]
    command = sys.argv[2:]
    io_path = out_path + ".io"
    if os.name == "nt":
        diagnose(out_path + ".diag", out_path + ".probe")
    err = None
    if os.name == "nt":  # the console this process is attached to, which is the pseudo console
        try:
            err = open("CONOUT$", "r+b", buffering=0)
        except OSError:
            err = None
    with open(out_path, "wb") as out:
        proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        if os.name == "nt":
            while proc.poll() is None:
                value = bytes_read(proc._handle)
                if value is not None:
                    write_io(io_path, value)
                time.sleep(0.25)
        code = proc.wait()
        if err is not None:
            err.close()
        if os.name == "nt":  # final count, so even a short run leaves a reading
            value = bytes_read(proc._handle)
            if value is not None:
                write_io(io_path, value)
    sys.exit(code)


if __name__ == "__main__":
    main()
