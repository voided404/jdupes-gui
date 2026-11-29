# Windows build

`build-windows.sh` produces `dist/windows/jdupes-gui-setup.exe` (an installer)
and `dist/windows/jdupes-gui-portable.zip` (the same folder, no install).

Run it from an **MSYS2 MINGW64** shell in the repository root.

## What it bundles
- MinGW64 Python with PyGObject, GTK 3 and the GI typelibs.
- `jdupes.exe`, built from the upstream jdupes 1.27.3 release (static link).
- Every DLL the above needs. `collect_dlls.py` walks the import tables.
- GDK-pixbuf loaders, Adwaita and hicolor icons, GSettings schemas.
- `jdupes-gui.pyw`, a launcher that points GTK at those files and then runs
  the unchanged `jdupes-gui` script. It also rebuilds the pixbuf loader cache
  for the install location, because the build-time cache has build paths.

The installer puts the program in `Program Files\jdupes-gui`, adds a Start
menu entry that runs with `pythonw.exe` (no console window), and registers an
uninstaller.

## Verification status
- `jdupes.exe` was cross-compiled with MinGW from the jdupes 1.27.3 and libjodycode 3.1 sources, linked statically with `-municode`. Its only imports are `KERNEL32.dll` and `msvcrt.dll`. It has **not** been run on Windows.
- `collect_dlls.py` was run against the real MinGW `python.exe`, the PyGObject `.pyd` files and `libgtk-3-0.dll`, and found 47 DLLs.
- `installer.nsi` was compiled with NSIS 3.09 on Linux, using a dummy folder.
- `build-windows.sh` and `jdupes-gui.pyw` were syntax-checked only. They have **not** been run end to end. Wine does not start in the environment used for these checks, so the GTK runtime has not been run under Windows. Run the build on a Windows machine before distributing it.
- The Windows pseudo-console progress path (`_run_in_conpty`) has not been run on Windows. Its byte-level stream handling is tested on Linux. If the console cannot be created, the app falls back to running jdupes without progress.
