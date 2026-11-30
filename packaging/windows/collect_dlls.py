#!/usr/bin/env python3
"""Copy the DLLs that a set of Windows binaries needs from a MinGW prefix.

Follows the import tables of the given files recursively (using objdump -p).
Only DLLs that exist in --search are copied; anything else is assumed to be a
Windows system DLL that every machine already has.

usage: collect_dlls.py --search MINGW_BIN --target STAGE_DIR [--objdump objdump] FILE_OR_GLOB...
"""
import argparse
import glob
import os
import re
import shutil
import subprocess


def imported_dlls(path, objdump):
    out = subprocess.run([objdump, "-p", path], capture_output=True, text=True, check=True).stdout
    return re.findall(r"DLL Name: (\S+)", out)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--search", required=True, help="directory holding the MinGW DLLs")
    parser.add_argument("--target", required=True, help="directory to copy the DLLs into")
    parser.add_argument("--objdump", default="objdump")
    parser.add_argument("roots", nargs="+", help="files or glob patterns to start from")
    args = parser.parse_args()

    available = {}
    for name in os.listdir(args.search):
        if name.lower().endswith(".dll"):
            available[name.lower()] = os.path.join(args.search, name)

    roots = []
    for pattern in args.roots:
        matches = glob.glob(pattern)
        if not matches:
            raise SystemExit("no file matches: " + pattern)
        roots.extend(matches)

    scanned = set()
    needed = set()
    queue = [os.path.abspath(r) for r in roots]
    # A DLL named as a root is needed too, not only what it imports. libgtk-3-0.dll
    # is named this way: nothing imports GTK, so without this it was never copied.
    for root in roots:
        name = os.path.basename(root).lower()
        if name.endswith(".dll") and name in available:
            needed.add(os.path.abspath(available[name]))
    while queue:
        path = queue.pop()
        if path in scanned:
            continue
        scanned.add(path)
        for dll in imported_dlls(path, args.objdump):
            found = available.get(dll.lower())
            if found is None:
                continue  # Windows system DLL
            found = os.path.abspath(found)
            if found not in needed:
                needed.add(found)
                queue.append(found)

    os.makedirs(args.target, exist_ok=True)
    for path in sorted(needed):
        shutil.copy2(path, os.path.join(args.target, os.path.basename(path)))
    print("copied %d DLLs to %s" % (len(needed), args.target))


if __name__ == "__main__":
    main()
