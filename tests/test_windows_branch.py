"""Exercise the Windows code branch (pipe instead of pty) on Linux by forcing IS_WINDOWS."""
import importlib.machinery, importlib.util, subprocess, sys
sys.argv += []
loader = importlib.machinery.SourceFileLoader("g", sys.argv[1])
spec = importlib.util.spec_from_loader("g", loader); g = importlib.util.module_from_spec(spec); loader.exec_module(g)
fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c: fails.append(m)

cmd = ["jdupes", "-S", "--order=name", "/tmp/jdtest4/a", "/tmp/jdtest4/b"]
pty_out, pty_rc, pty_msgs = g.run_jdupes(cmd)
g.IS_WINDOWS = True
try:
    pipe_out, pipe_rc, pipe_msgs = g.run_jdupes(cmd)
    check(pipe_rc == pty_rc == 0, "pipe branch returns the same exit status")
    check(pipe_out == pty_out, "pipe branch stdout identical to pty branch")
    bad_out, bad_rc, bad_msgs = g.run_jdupes(["jdupes", "-S", "/nonexistent_dir_x", "/tmp/jdtest4/a"])
    check(bad_rc == 1 and bad_msgs == ["could not stat dir /nonexistent_dir_x"], f"pipe branch reports jdupes errors: {bad_msgs}")
    try:
        g.run_jdupes(["jdupes-not-here-xyz"])
        check(False, "missing binary raises OSError on pipe branch")
    except OSError:
        check(True, "missing binary raises OSError on pipe branch")
    seen = []
    g.run_jdupes(cmd, progress_cb=seen.append)
    check(seen == [], "no progress is parsed on the pipe branch (jdupes sees no terminal)")
finally:
    g.IS_WINDOWS = False

# CRLF output, as written by Windows builds of jdupes
crlf = "1234 bytes each:\r\nC:\\data\\a.bin\r\nC:\\data\\b.bin\r\n\r\n99 bytes each:\r\nC:\\x\\1\r\nC:\\x\\2\r\n\r\n"
groups = g.parse_jdupes_groups(crlf)
check(groups == [["1234 bytes each:", "C:\\data\\a.bin", "C:\\data\\b.bin"], ["99 bytes each:", "C:\\x\\1", "C:\\x\\2"]],
      "CRLF output parsed with no stray carriage returns")
check(g.parse_jdupes_groups("No duplicates found.\r\n") == [], "CRLF 'No duplicates found.' is not a group")

# ANSI code page output (non-UTF-8 bytes) is accepted on Windows and rejected elsewhere
ansi = "5 bytes each:\nC:\\caf\xe9.txt\nC:\\b.txt\n".encode("cp1252")
g.IS_WINDOWS = True
try:
    check("café" in g.decode_jdupes_output(ansi, "cp1252"), "ANSI-encoded names decoded on Windows")
finally:
    g.IS_WINDOWS = False
try:
    g.decode_jdupes_output(ansi)
    check(False, "non-UTF-8 output rejected off Windows")
except UnicodeDecodeError:
    check(True, "non-UTF-8 output rejected off Windows")

print("\nFAILURES:", fails or "none")
sys.exit(1 if fails else 0)
