"""Launcher for the packaged Windows build.

Lives next to python.exe in the installed folder. It points GTK at the bundled
runtime and then runs the application script, so the app itself is unchanged.
"""
import os
import runpy
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PIXBUF_DIR = os.path.join(HERE, "lib", "gdk-pixbuf-2.0", "2.10.0")

if hasattr(os, "add_dll_directory"):  # Python 3.8+ on Windows: where GTK's DLLs are
    os.add_dll_directory(HERE)
os.environ["PATH"] = HERE + os.pathsep + os.environ.get("PATH", "")  # finds jdupes.exe
os.environ["GI_TYPELIB_PATH"] = os.path.join(HERE, "lib", "girepository-1.0")
os.environ["XDG_DATA_DIRS"] = os.path.join(HERE, "share")
os.environ["GSETTINGS_SCHEMA_DIR"] = os.path.join(HERE, "share", "glib-2.0", "schemas")
os.environ["GDK_PIXBUF_MODULEDIR"] = os.path.join(PIXBUF_DIR, "loaders")

# The loader cache written at build time holds build-machine paths, so rebuild
# it for the install location, in the user's own data folder.
cache_dir = os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "jdupes-gui")
os.makedirs(cache_dir, exist_ok=True)
cache_file = os.path.join(cache_dir, "loaders.cache")
try:
    import subprocess
    query = subprocess.run([os.path.join(HERE, "gdk-pixbuf-query-loaders.exe")],
                           capture_output=True, check=True,
                           env=dict(os.environ, GDK_PIXBUF_MODULEDIR=os.environ["GDK_PIXBUF_MODULEDIR"]))
    with open(cache_file, "wb") as f:
        f.write(query.stdout)
    os.environ["GDK_PIXBUF_MODULE_FILE"] = cache_file
except (OSError, subprocess.CalledProcessError):
    pass  # without the cache GTK still runs, just without some image formats

sys.argv = [os.path.join(HERE, "jdupes-gui")]
runpy.run_path(sys.argv[0], run_name="__main__")
