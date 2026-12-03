#!/usr/bin/env bash
# Build the portable Windows release of jdupes-gui.
#
# Run from an MSYS2 "MINGW64" shell in the repository:
#     packaging/windows/build-windows.sh
# Output in dist/windows/:
#     jdupes-gui/                         the program folder: double-click jdupes-gui.exe
#                                         (auto-dedupe manager: autodedupe-manager.exe)
#     jdupes-gui-portable-<version>.zip   that folder, zipped for distribution
# APP_VERSION must be a semantic version, e.g. 1.0.0 or 1.0.0-beta.1.
set -euo pipefail

JDUPES_VERSION=1.27.3
APP_VERSION=${APP_VERSION:?set APP_VERSION to a semantic version, e.g. 1.0.0-beta.1}
if ! printf '%s' "$APP_VERSION" | grep -Eq '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9A-Za-z.-]+)?$'; then
    echo "not a semantic version: $APP_VERSION" >&2
    exit 1
fi
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
HERE=$ROOT/packaging/windows
OUT=$ROOT/dist/windows
STAGE=$OUT/jdupes-gui
MINGW=${MSYSTEM_PREFIX:-/mingw64}
PY_DIR=$(python -c 'import sys; print("python%d.%d" % sys.version_info[:2])')

pacman -S --needed --noconfirm \
    mingw-w64-x86_64-python \
    mingw-w64-x86_64-python-pip \
    mingw-w64-x86_64-python-gobject \
    mingw-w64-x86_64-gtk3 \
    mingw-w64-x86_64-gcc \
    make \
    mingw-w64-x86_64-make \
    zip

# send2trash is not in the pacman repositories the runner resolves, so it is
# installed with pip into the MinGW Python; it is then copied with the stdlib.
python -m pip install --no-cache-dir --disable-pip-version-check --break-system-packages send2trash

rm -rf "$OUT"
mkdir -p "$OUT/src" "$STAGE"

# 1. jdupes.exe, from the same upstream release the app was tested with, and the
#    libjodycode library it needs (jdupes 1.27.3 is built against libjodycode 3.1).
#    Both tarballs are the upstream sources as published in the Ubuntu archive.
curl -fL -o "$OUT/src/jdupes.tar.gz" \
    "http://archive.ubuntu.com/ubuntu/pool/universe/j/jdupes/jdupes_$JDUPES_VERSION.orig.tar.gz"
curl -fL -o "$OUT/src/libjodycode.tar.gz" \
    "http://archive.ubuntu.com/ubuntu/pool/universe/libj/libjodycode/libjodycode_3.1.orig.tar.gz"
# The upstream tarball has symlinks in its testdir; Windows cannot create them
# without extra privileges, and they are not needed to build.
tar -xzf "$OUT/src/jdupes.tar.gz" -C "$OUT/src" --exclude='*/testdir*'
JDUPES_SRC="$OUT/src/jdupes-$JDUPES_VERSION"
# jdupes looks for libjodycode in ../libjodycode, next to its own directory.
mkdir -p "$OUT/src/libjodycode"
tar -xzf "$OUT/src/libjodycode.tar.gz" -C "$OUT/src/libjodycode" --strip-components=1

# OS=Windows_NT is how upstream selects its Windows code; the Makefiles then try
# to link a shared library, so only the object files are built here and the
# program is linked by hand as a static, Unicode-entry (-municode) executable.
make -C "$OUT/src/libjodycode" OS=Windows_NT CC=gcc AR=ar staticlib
make -C "$JDUPES_SRC" OS=Windows_NT CC=gcc -k -j"$(nproc)" || true
gcc -O2 -static -municode "$JDUPES_SRC"/*.o "$OUT/src/libjodycode/libjodycode.a" -o "$STAGE/jdupes.exe"

# 2. Python and the GTK runtime.
cp "$MINGW/bin/python.exe" "$MINGW/bin/pythonw.exe" "$STAGE/"
# MinGW Python finds its standard library at lib/pythonX.Y next to python.exe, so
# the stdlib (and site-packages, where pip put send2trash and gi) go there.
mkdir -p "$STAGE/lib"
cp -r "$MINGW/lib/$PY_DIR" "$STAGE/lib/"
cp -r "$MINGW/lib/girepository-1.0" "$STAGE/lib/"
cp -r "$MINGW/lib/gdk-pixbuf-2.0" "$STAGE/lib/"
cp "$MINGW/bin/gdk-pixbuf-query-loaders.exe" "$STAGE/"
mkdir -p "$STAGE/share/glib-2.0" "$STAGE/share/icons"
cp -r "$MINGW/share/glib-2.0/schemas" "$STAGE/share/glib-2.0/"
# GTK's file chooser (Add Folder) needs its GSettings schemas compiled; without
# gschemas.compiled, GLib aborts when the dialog opens.
glib-compile-schemas "$STAGE/share/glib-2.0/schemas"
cp -r "$MINGW/share/icons/Adwaita" "$MINGW/share/icons/hicolor" "$STAGE/share/icons/"

# Every DLL those files need, found by walking their import tables. This runs
# the native Windows Python, so every path must be in Windows form (cygpath -w);
# MSYS paths such as /d/a/... are not understood by glob or os.listdir there.
W_STAGE=$(cygpath -w "$STAGE")
W_MINGW=$(cygpath -w "$MINGW")
python "$HERE/collect_dlls.py" --search "$W_MINGW\\bin" --target "$W_STAGE" --objdump objdump \
    "$W_STAGE\\python.exe" "$W_STAGE\\gdk-pixbuf-query-loaders.exe" \
    "$W_STAGE\\lib\\$PY_DIR\\site-packages\\gi\\*.pyd" \
    "$W_STAGE\\lib\\gdk-pixbuf-2.0\\2.10.0\\loaders\\*.dll" \
    "$W_MINGW\\bin\\libgtk-3-0.dll" "$W_MINGW\\bin\\libgdk-3-0.dll"

# 3. The application: launcher plus the app script, unchanged.
cp "$HERE/jdupes-gui.pyw" "$ROOT/jdupes-gui" "$ROOT/jdupes-run.py" "$STAGE/"
# Auto-dedupe (manager, tray icon, watcher), started through the same launcher.
cp "$ROOT/autodedupe/autodedupe-manager" "$ROOT/autodedupe/autodedupe-tray" \
   "$ROOT/autodedupe/autodedupe-watcher" "$ROOT/autodedupe/autodedupe_core.py" \
   "$ROOT/autodedupe/autodedupe_service.py" "$STAGE/"
# Drop test and development folders that are not needed at run time.
rm -rf "$STAGE/lib/$PY_DIR/test" "$STAGE/lib/$PY_DIR/idlelib" "$STAGE/lib/$PY_DIR/ensurepip"

# 4. Launchers. jdupes-gui.exe starts pythonw.exe on jdupes-gui.pyw; the copy named
#    autodedupe-manager.exe opens the auto-dedupe manager. Only Windows system DLLs are needed.
gcc -O2 -municode -mwindows -Wall "$HERE/launcher.c" -o "$STAGE/jdupes-gui.exe" -luser32
cp "$STAGE/jdupes-gui.exe" "$STAGE/autodedupe-manager.exe"

# 5. Portable archive: unzip it anywhere and double-click jdupes-gui.exe.
(cd "$OUT" && zip -qr "jdupes-gui-portable-$APP_VERSION.zip" jdupes-gui)

echo "Built $STAGE (double-click jdupes-gui.exe) and $OUT/jdupes-gui-portable-$APP_VERSION.zip"
