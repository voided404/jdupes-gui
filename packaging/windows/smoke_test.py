#!/usr/bin/env python3
"""Smoke test for jdupes-gui, run on a Windows runner with the MSYS2 MINGW64 Python.

usage: smoke_test.py PATH_TO_jdupes-gui

Runs real jdupes searches (including the pseudo-console progress path, which
is what the Windows build relies on), a missing-folder error, and the link
primitives. Exits 1 if any check fails.
"""
import importlib.machinery
import importlib.util
import os
import shutil
import sys
import tempfile

checks_failed = []


def check(ok, message):
    print(("PASS " if ok else "FAIL ") + message, flush=True)
    if not ok:
        checks_failed.append(message)


def load_app(path):
    loader = importlib.machinery.SourceFileLoader("jdupes_gui_app", path)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def make_tree(root):
    # Spaces in the folder names exercise the command-line quoting.
    a = os.path.join(root, "folder with spaces", "a")
    b = os.path.join(root, "folder with spaces", "b")
    os.makedirs(a)
    os.makedirs(b)
    for i in range(4):
        path = os.path.join(a, "big%d.bin" % i)
        with open(path, "wb") as f:
            f.write(bytes([i + 1]) * (64 * 1024 * 1024))
        shutil.copyfile(path, os.path.join(b, "copy%d.bin" % i))
    for i in range(20):
        with open(os.path.join(a, "small%d.txt" % i), "w") as f:
            f.write("small %d\n" % i)
    return a, b


def main():
    app = load_app(sys.argv[1])
    root = tempfile.mkdtemp(prefix="jdupes smoke ")
    try:
        a, b = make_tree(root)
        command = ["jdupes", "-S", "--order=name", a, b]

        check(app.IS_WINDOWS == (sys.platform == "win32"), "platform detected as %s" % sys.platform)
        import shutil as _which_shutil
        print("jdupes resolves to:", _which_shutil.which("jdupes"), flush=True)
        if app.IS_WINDOWS:
            print("cmd line:", app.cmd_line_for_jdupes(command, os.path.join(root, "x.out")), flush=True)
            # TEMPORARY probe: which cmd.exe command lines work on the console path?
            probe_dir = os.path.join(root, "probe")
            os.makedirs(probe_dir)
            original_line = app.cmd_line_for_jdupes
            cmd_exe = r"C:\Windows\System32\cmd.exe"
            variants = {
                "echo": '"%s" /d /c "echo hello 1>OUT"' % cmd_exe,
                "echo-s": '"%s" /d /s /c "echo hello 1>OUT"' % cmd_exe,
                "jdupes-V-s": '"%s" /d /s /c "jdupes -V 1>OUT"' % cmd_exe,
                "jdupes-V-full": '"%s" /d /s /c ""%s" -V 1>OUT"' % (cmd_exe, shutil.which("jdupes")),
            }
            for name, template in variants.items():
                out_path = os.path.join(probe_dir, name + ".out")
                line = template.replace("OUT", out_path)
                app.cmd_line_for_jdupes = lambda c, o, _line=line: _line
                try:
                    rc, msgs = app._run_in_conpty(["jdupes", "-V"], out_path, lambda *a: None, None)
                    content = open(out_path, "rb").read()[:200]
                    print("PROBE %s rc=%s msgs=%s out=%r" % (name, rc, msgs[:3], content), flush=True)
                except Exception as exc:
                    print("PROBE %s raised %r" % (name, exc), flush=True)
            app.cmd_line_for_jdupes = original_line

        if app.IS_WINDOWS:
            # Exercise the pseudo console directly so a failure reports its reason.
            fd, out_path = tempfile.mkstemp(suffix=".out")
            os.close(fd)
            console_events = []
            try:
                app._run_in_conpty(command, out_path, console_events.append, None)
                check(True, "pseudo console could be created and jdupes ran in it")
                check(len(console_events) > 0,
                      "jdupes progress read through the pseudo console (%d updates)" % len(console_events))
            except app._ConPTYUnavailable as exc:
                check(False, "pseudo console could be created: %s" % exc)
            finally:
                os.remove(out_path)

        events = []
        stdout, returncode, messages = app.run_jdupes(command, progress_cb=events.append)
        groups = app.parse_jdupes_groups(stdout)
        check(returncode == 0, "jdupes exits with status 0 (got %d)" % returncode)
        check(len(groups) == 4, "four duplicate groups found (%d)" % len(groups))
        check(all("folder with spaces" in line for group in groups for line in group[1:]),
              "every duplicate path is reported in full")
        check(not messages, "no messages on a clean run: %s" % messages)
        check(len(events) > 0, "progress updates received from run_jdupes (%d)" % len(events))

        stdout, returncode, messages = app.run_jdupes(["jdupes", "-S", os.path.join(root, "missing dir"), a])
        check(returncode != 0 and len(messages) > 0,
              "a missing folder is reported as an error (status %d)" % returncode)

        # Link primitives on this file system. They need two duplicate groups.
        if len(groups) < 2:
            check(False, "link checks skipped: %d duplicate group(s) found, need 2" % len(groups))
        else:
            group = groups[0]
            keep, dup = group[1], group[2]
            size = os.path.getsize(dup)
            freed = app.replace_with_link(dup, keep, app.LINK_HARD)
            check(os.stat(dup).st_ino == os.stat(keep).st_ino and freed == size,
                  "hard link replaces a copy and frees %d bytes" % freed)

            keep, dup = groups[1][1], groups[1][2]
            try:
                freed = app.replace_with_link(dup, keep, app.LINK_SYMBOLIC)
                check(os.path.islink(dup) and freed == os.path.getsize(keep),
                      "symbolic link replaces a copy (needs no special privilege on this runner)")
            except OSError as exc:
                check(False, "symbolic link can be created: %s" % exc)

        if app.IS_WINDOWS:  # the Windows build bundles send2trash for "Move to trash"
            check(importlib.util.find_spec("send2trash") is not None, "send2trash is bundled")
    finally:
        shutil.rmtree(root, ignore_errors=True)

    if checks_failed:
        print("\n%d check(s) failed" % len(checks_failed))
        sys.exit(1)
    print("\nall checks passed")


if __name__ == "__main__":
    main()
