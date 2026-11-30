"""Launcher for the packaged Windows build.

Lives next to python.exe in the installed folder. It points GTK at the bundled
runtime and then runs the application script, so the app itself is unchanged.

The shortcut starts this with pythonw.exe, which has no console, so any error
would vanish. Everything is written to %LOCALAPPDATA%\\jdupes-gui\\launch.log,
including tracebacks and GTK/GLib warnings.

Given the name of one of the auto-dedupe programs as its first argument
(autodedupe-manager, autodedupe-tray or autodedupe-watcher), it runs that program
instead, logging to <name>.log in the same folder; any further arguments are passed on.
"""
import faulthandler
import os
import runpy
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
PROGRAMS = ("autodedupe-manager", "autodedupe-tray", "autodedupe-watcher")
PROGRAM = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] in PROGRAMS else "jdupes-gui"
PROGRAM_ARGS = sys.argv[2:] if PROGRAM != "jdupes-gui" else []
PIXBUF_DIR = os.path.join(HERE, "lib", "gdk-pixbuf-2.0", "2.10.0")

LOG_DIR = os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "jdupes-gui")
os.makedirs(LOG_DIR, exist_ok=True)
LOG_NAME = "launch.log" if PROGRAM == "jdupes-gui" else PROGRAM + ".log"
log = open(os.path.join(LOG_DIR, LOG_NAME), "a", buffering=1, encoding="utf-8", errors="replace")
log.write("\n=== %s  started from %s ===\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), HERE))
# Send Python's output and the C runtime's (GTK and GLib warnings) to the log.
sys.stdout = sys.stderr = log
os.dup2(log.fileno(), 1)
os.dup2(log.fileno(), 2)
faulthandler.enable(file=log)


def _log_uncaught(exc_type, exc, tb):
    log.write("UNCAUGHT EXCEPTION:\n" + "".join(traceback.format_exception(exc_type, exc, tb)))


sys.excepthook = _log_uncaught

if hasattr(os, "add_dll_directory"):  # Python 3.8+ on Windows: where GTK's DLLs are
    os.add_dll_directory(HERE)
os.environ["PATH"] = HERE + os.pathsep + os.environ.get("PATH", "")  # finds jdupes.exe
os.environ["GI_TYPELIB_PATH"] = os.path.join(HERE, "lib", "girepository-1.0")
os.environ["XDG_DATA_DIRS"] = os.path.join(HERE, "share")
os.environ["GSETTINGS_SCHEMA_DIR"] = os.path.join(HERE, "share", "glib-2.0", "schemas")
os.environ["GDK_PIXBUF_MODULEDIR"] = os.path.join(PIXBUF_DIR, "loaders")

# The loader cache written at build time holds build-machine paths, so rebuild
# it for the install location, in the user's own data folder.
cache_file = os.path.join(LOG_DIR, "loaders.cache")
try:
    import subprocess
    query = subprocess.run([os.path.join(HERE, "gdk-pixbuf-query-loaders.exe")],
                           capture_output=True, check=True,
                           env=dict(os.environ, GDK_PIXBUF_MODULEDIR=os.environ["GDK_PIXBUF_MODULEDIR"]))
    with open(cache_file, "wb") as f:
        f.write(query.stdout)
    os.environ["GDK_PIXBUF_MODULE_FILE"] = cache_file
except (OSError, subprocess.CalledProcessError) as exc:
    log.write("pixbuf loader cache not built (images may be missing): %r\n" % (exc,))

log.write("starting the application\n")
sys.argv = [os.path.join(HERE, PROGRAM)] + PROGRAM_ARGS
runpy.run_path(sys.argv[0], run_name="__main__")
log.write("application returned normally\n")
