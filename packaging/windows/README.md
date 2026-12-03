# Windows build

`build-windows.sh` produces a portable folder, `dist/windows/jdupes-gui/`, and
`dist/windows/jdupes-gui-portable-<version>.zip` with the same folder inside.
There is no installer. Unzip the folder anywhere and double-click
`jdupes-gui.exe`. `autodedupe-manager.exe` opens the auto-dedupe manager.

Run the build from an **MSYS2 MINGW64** shell in the repository root.

## What it bundles
- MinGW64 Python with PyGObject, GTK 3 and the GI typelibs.
- `jdupes.exe`, built from the upstream jdupes 1.27.3 release (static link).
- Every DLL the above needs. `collect_dlls.py` walks the import tables.
- GDK-pixbuf loaders, Adwaita and hicolor icons, GSettings schemas.
- `jdupes-gui.pyw`, a script that points GTK at those files and then runs
  the unchanged `jdupes-gui` script. It also rebuilds the pixbuf loader cache
  for the folder's location, because the build-time cache has build paths.
- `launcher.c`, compiled to `jdupes-gui.exe` (and a copy named
  `autodedupe-manager.exe`). It starts the bundled `pythonw.exe` on the script
  with no console window. It needs only Windows system DLLs.
- The auto-dedupe watcher and tray, which start at login from the per-user Run
  key. That key stores the folder's current path, so if the folder is moved,
  turn autostart off and on again from the manager.

## Verification status
- `jdupes.exe` was cross-compiled with MinGW from the jdupes 1.27.3 and libjodycode 3.1 sources, linked statically with `-municode`. Its only imports are `KERNEL32.dll` and `msvcrt.dll`. It has **not** been run on Windows.
- `collect_dlls.py` was run against the real MinGW `python.exe`, the PyGObject `.pyd` files and `libgtk-3-0.dll`, and found 47 DLLs.
- The NSIS installer was removed. `launcher.c` has not been compiled yet. Its CI step compiles it, then double-clicks the exe and checks that a window opens.
- `build-windows.sh` and `jdupes-gui.pyw` were syntax-checked only. They have **not** been run end to end. Wine does not start in the environment used for these checks, so the GTK runtime has not been run under Windows. Run the build on a Windows machine before distributing it.
- The Windows pseudo-console progress path (`_run_in_conpty`) has not been run on Windows. Its byte-level stream handling is tested on Linux. If the console cannot be created, the app falls back to running jdupes without progress.
