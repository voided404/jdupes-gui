"""Import each GObject-introspection module the app needs, the normal way, and say which fail.

Run with the bundled python.exe in the clean environment the shortcut uses.
"""
import gi

MODULES = [("GLib", "2.0"), ("GObject", "2.0"), ("Gio", "2.0"), ("GdkPixbuf", "2.0"),
           ("Pango", "1.0"), ("Atk", "1.0"), ("Gdk", "3.0"), ("Gtk", "3.0")]
for name, version in MODULES:
    try:
        gi.require_version(name, version)
        namespace = {}
        exec("from gi.repository import %s as module" % name, namespace)  # the same import the app uses
        print("OK   %s %s" % (name, version), flush=True)
    except Exception as exc:  # diagnostic: report every failure
        print("FAIL %s %s: %r" % (name, version, exc), flush=True)

# Gtk.Widget implements these interfaces; a GType that is not registered as an
# interface makes the Gtk override fail with "must be an interface".
try:
    from gi.repository import GObject
    for type_name in ("AtkImplementorIface", "GtkBuildable", "GtkWidget", "AtkObject"):
        gtype = GObject.type_from_name(type_name)
        is_iface = GObject.type_is_a(gtype, GObject.TYPE_INTERFACE) if gtype else None
        print("TYPE %s gtype=%s interface=%s" % (type_name, gtype, is_iface), flush=True)
except Exception as exc:
    print("TYPE check failed: %r" % (exc,), flush=True)
