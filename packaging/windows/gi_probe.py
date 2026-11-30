"""Import each GObject-introspection module the app needs, one at a time, and say which fail.

Run with the bundled python.exe in the clean environment the shortcut uses.
"""
import gi

MODULES = [("GLib", "2.0"), ("GObject", "2.0"), ("Gio", "2.0"), ("GdkPixbuf", "2.0"),
           ("Pango", "1.0"), ("Atk", "1.0"), ("Gdk", "3.0"), ("Gtk", "3.0")]
for name, version in MODULES:
    try:
        gi.require_version(name, version)
        module = __import__("gi.repository." + name, fromlist=[name])
        getattr(module, name)
        print("OK   %s %s" % (name, version), flush=True)
    except Exception as exc:  # diagnostic: report every failure
        print("FAIL %s %s: %r" % (name, version, exc), flush=True)
