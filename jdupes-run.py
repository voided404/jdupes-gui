#!/usr/bin/env python3
"""Run jdupes with its stdout going to a file. Used on Windows.

The app starts this script inside a Windows pseudo console. The script starts
jdupes and leaves jdupes's stderr alone, so it inherits the console: jdupes then
sees a terminal and prints its progress there. Results go to the file given
first. Exits with jdupes's exit code.

usage: jdupes-run.py OUT_FILE JDUPES_ARG...
"""
import subprocess
import sys


def main():
    out_path = sys.argv[1]
    command = sys.argv[2:]
    with open(out_path, "wb") as out:
        proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out)
        code = proc.wait()
    sys.exit(code)


if __name__ == "__main__":
    main()
