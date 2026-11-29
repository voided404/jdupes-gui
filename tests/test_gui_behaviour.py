import importlib.machinery, importlib.util, os, subprocess, sys, threading, time
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

path = sys.argv[1]
failures = []
def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond: failures.append(msg)

def load(p):
    loader = importlib.machinery.SourceFileLoader("jdupes_gui_" + str(abs(hash(p))), p)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    m = importlib.util.module_from_spec(spec); loader.exec_module(m); return m

def pump(seconds=0.0):
    end = time.monotonic() + seconds
    while True:
        while Gtk.events_pending(): Gtk.main_iteration_do(False)
        if time.monotonic() >= end: break
        time.sleep(0.002)

def wait_idle(sec, timeout=60):
    end = time.monotonic() + timeout
    while sec._running and time.monotonic() < end:
        pump(0.005)
    pump(0.1)

errors = []
os.system("rm -rf /tmp/nodup /tmp/badname && mkdir -p /tmp/nodup/a /tmp/nodup/b /tmp/badname/a /tmp/badname/b && echo one > /tmp/nodup/a/x.txt && echo two two > /tmp/nodup/b/y.txt && printf same > \"/tmp/badname/a/$(printf 'bad\\377.txt')\" && printf same > \"/tmp/badname/b/$(printf 'bad\\377.txt')\"")

def wait_op(tv, timeout=60):
    end = time.monotonic() + timeout
    while tv.operation_running and time.monotonic() < end:
        pump(0.005)
    pump(0.1)

def make_window(mod, folders):
    win = mod.GfdupesWindow("t")
    stack = win.get_child().get_children()[1]
    stack.set_visible_child_name("second")
    sec = stack.get_child_by_name("second")
    for f in folders: sec.first_box.list_store.append([True, f])
    sec.update_run_button_enable()
    sec._show_error = lambda text, secondary="", details="", warning=False: errors.append((text, (secondary + " " + details).strip()))
    pump(0.2)
    return win, sec

def rows(store):
    return [(p[1], [c[1] for c in p.iterchildren()]) for p in store]

new = load(path)
orig = load("/tmp/jdupes_gui_orig.py")

# --- A. copy-to-clipboard command matches the original exactly
w1, s1 = make_window(new, ["/tmp/jdtest3/a", "/tmp/jdtest3/b"])
w0, s0 = make_window(orig, ["/tmp/jdtest3/a", "/tmp/jdtest3/b"])
s1.opt_zeromatch.set_active(True); s0.opt_zeromatch.set_active(True)
s1.opt_nohidden.set_active(True); s0.opt_nohidden.set_active(True)
check(s1.generate_command(quiet=True) == s0.generate_command(),
      "copied command identical to original: " + " ".join(s1.generate_command(quiet=True)))
check("-q" not in s1.generate_command(), "run command does not suppress progress (no -q)")
w0.destroy()

# --- B. search filter after the model swap
sec = s1
sec._running = False
sec.run_button_clicked(None)
wait_idle(sec)
tv = sec.third_box
check(len(tv.store_filter) == 6, f"6 groups shown after run (got {len(tv.store_filter)})")
tv.search_entry.set_text("huge3")
pump(0.2)
check(len(tv.store_filter) == 1, f"search 'huge3' shows 1 group (got {len(tv.store_filter)})")
tv.search_entry.set_text("nomatchxyz")
pump(0.2)
check(len(tv.store_filter) == 0, "search with no match shows 0 groups")
tv.search_entry.set_text("")
pump(0.2)
check(len(tv.store_filter) == 6, "clearing search shows all 6 groups again")
check(tv.file_view.get_model() is tv.store_filter, "view is attached to the current filtered model")

# --- C. progress label formatting for scanning and hashing
sec._show_progress(("scanning", "Scanning: 5 files, 1 items (in 1 specified)"))
check(sec.progress_bar.get_text() == "Scanning: 5 files, 1 items (in 1 specified)", "scanning label text")
sec._show_progress(("hashing", 3, 10, 1, 30))
check(sec.progress_bar.get_text() == "Hashing: 3 of 10 files, 1 pairs matched (30%)" and abs(sec.progress_bar.get_fraction() - 0.3) < 1e-6,
      "hashing label text and bar fraction")
w1.destroy(); pump(0.1)

os.system("rm -rf /tmp/deltest && mkdir -p /tmp/deltest/a /tmp/deltest/b && cd /tmp/deltest && for i in 1 2 3; do echo \"content $i\" > a/f$i.txt; cp a/f$i.txt b/g$i.txt; done && echo unique > a/unique.txt")

# --- D. error exit from jdupes -> dialog, UI recovers, other folders still shown
w2, s2 = make_window(new, ["/tmp/deltest/a", "/tmp/deltest/b"])
s2._show_error = lambda text, secondary="", details="", warning=False: errors.append((text, (secondary + " " + details).strip()))
orig_cmd = s2.generate_command
s2.generate_command = lambda quiet=False: orig_cmd(quiet) + ["/nonexistent_folder_for_test"]
s2.run_button_clicked(None)
wait_idle(s2)
check(len(errors) == 1 and errors[0][0] == "jdupes exited with status 1" and "could not stat" in errors[0][1],
      f"non-zero exit shows error dialog: {errors[:1]}")
check(len(s2.third_box.store_filter) == 3, "results still shown after a jdupes error (3 groups)")
check(s2.run_btt.get_sensitive() and not s2.progress_box.get_visible(), "run button re-enabled, progress hidden after error")
s2.generate_command = orig_cmd

# --- D2. no duplicates: jdupes' 'No duplicates found.' must not become a group, and the UI must recover
w4, s4 = make_window(new, ["/tmp/nodup/a", "/tmp/nodup/b"])
s4.run_button_clicked(None)
wait_idle(s4)
check(len(s4.third_box.store_filter) == 0 and len(s4.third_box.file_store) == 0, "no-duplicates run shows no bogus group")
check(s4.run_btt.get_sensitive() and not s4._running, "run button usable again after a no-duplicates run")
w4.destroy(); pump(0.1)

# --- E. jdupes missing -> 'Could not run jdupes' and UI recovers
errors.clear()
s2.generate_command = lambda quiet=False: ["jdupes-does-not-exist-xyz", "-S", "/tmp/deltest/a"]
s2.run_button_clicked(None)
wait_idle(s2)
check(len(errors) == 1 and errors[0][0] == "Could not run jdupes", f"missing binary shows error: {errors[:1]}")
check(not s2._running and s2.run_btt.get_sensitive(), "not stuck in running state after missing binary")
s2.generate_command = orig_cmd

# --- F. double run is ignored while running; buttons disabled meanwhile
w5, s5 = make_window(new, ["/tmp/jdtest3/a", "/tmp/jdtest3/b"])   # ~2 s job, so it is still running below
threads_before = threading.active_count()
s5.run_button_clicked(None)
pump(0.1)
check(s5._running, "run is still in progress 100 ms after start")
threads_now = threading.active_count()
s5.run_button_clicked(None)   # second click while running
check(threading.active_count() == threads_now and s5._running, "second run request ignored while running")
check(not s5.run_btt.get_sensitive(), "run button disabled while running")
wait_idle(s5)
check(not s5._running and s5.run_btt.get_sensitive(), "run button enabled again after the run")
check(len(s5.third_box.store_filter) == 6, "double-click run still yields exactly 6 groups")
w5.destroy(); pump(0.1)

# --- G. delete selected duplicates (confirm dialog answered YES)
s2.run_button_clicked(None)   # fresh run on the duplicate fixture (earlier failed run cleared the list)
wait_idle(s2)
delete_store_rows_before = rows(s2.third_box.file_store)
check(len(delete_store_rows_before) == 3, f"3 duplicate groups before delete: {len(delete_store_rows_before)}")
Gtk_MD = new.Gtk.MessageDialog
orig_run = Gtk_MD.run
Gtk_MD.run = lambda self: Gtk.ResponseType.YES
real_show_g = new.show_message_dialog
new.show_message_dialog = lambda *a, **k: None
try:
    s2.third_box.delete_selected_clicked(None)
    wait_op(s2.third_box)
finally:
    new.show_message_dialog = real_show_g
    Gtk_MD.run = orig_run
pump(0.1)
check(not os.path.exists("/tmp/deltest/b/g1.txt") and not os.path.exists("/tmp/deltest/b/g3.txt"),
      "checked duplicates deleted from disk")
check(os.path.exists("/tmp/deltest/a/f1.txt") and os.path.exists("/tmp/deltest/a/unique.txt"),
      "originals and unrelated files are kept")
check(len(s2.third_box.file_store) == 0, "groups with no duplicates left are removed from the list")
w2.destroy(); pump(0.1)

# --- H. closing the window during a run kills jdupes (no orphan process)
os.system("rm -rf /tmp/closetest && mkdir -p /tmp/closetest && cp -r /tmp/jdtest3/a /tmp/closetest/a && cp -r /tmp/jdtest3/b /tmp/closetest/b")
w3, s3 = make_window(new, ["/tmp/closetest/a", "/tmp/closetest/b"])
s3.run_button_clicked(None)
_t = time.monotonic() + 10
while s3._proc is None and time.monotonic() < _t:
    pump(0.01)
pump(0.2)
busy = subprocess.run(["pgrep", "-x", "jdupes"], capture_output=True).stdout.strip()
check(bool(busy), "jdupes is running when the window is closed")
w3.destroy()
end = time.monotonic() + 5
while time.monotonic() < end:
    pump(0.1)
    if not subprocess.run(["pgrep", "-x", "jdupes"], capture_output=True).stdout.strip(): break
check(not subprocess.run(["pgrep", "-x", "jdupes"], capture_output=True).stdout.strip(), "no jdupes process left running after close")
os.system("rm -rf /tmp/closetest")

# --- I. non-UTF-8 file names and unexpected worker exceptions are reported, not hung
w6, s6 = make_window(new, ["/tmp/badname/a", "/tmp/badname/b"])
s6._show_error = lambda text, secondary="", details="", warning=False: errors.append((text, (secondary + " " + details).strip()))
errors.clear()
s6.run_button_clicked(None)
wait_idle(s6)
check(len(errors) == 1 and errors[0][0].startswith("jdupes output could not be read"), f"non-UTF-8 name reported: {errors[:1]}")
check(not s6._running and s6.run_btt.get_sensitive(), "window recovers after non-UTF-8 error")
real_run = new.run_jdupes
new.run_jdupes = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
try:
    s6.run_button_clicked(None)
    wait_idle(s6)
finally:
    new.run_jdupes = real_run
check(len(errors) == 2 and errors[1][0] == "jdupes run failed" and errors[1][1] == "boom", f"unexpected exception reported: {errors[1:2]}")
check(not s6._running and s6.run_btt.get_sensitive(), "window recovers after unexpected exception")
w6.destroy(); pump(0.1)

# --- J. jdupes messages with exit 0 -> warning; failed deletes keep their group and are reported
warn_calls = []
w7, s7 = make_window(new, ["/tmp/deltest/a", "/tmp/deltest/b"])
s7._show_error = lambda text, secondary="", details="", warning=False: warn_calls.append((text, details, warning))
real_run_j = new.run_jdupes
new.run_jdupes = lambda *a, **k: ("", 0, ["Warning: something odd"])
try:
    s7.run_button_clicked(None)
    wait_idle(s7)
finally:
    new.run_jdupes = real_run_j
check(warn_calls and warn_calls[0][0] == "jdupes reported problems" and warn_calls[0][2] is True
      and warn_calls[0][1] == "Warning: something odd", f"messages with exit 0 shown as warning: {warn_calls[:1]}")
w7.destroy(); pump(0.1)

os.system("rm -rf /tmp/deltest && mkdir -p /tmp/deltest/a /tmp/deltest/b && cd /tmp/deltest && for i in 1 2; do echo \"content $i\" > a/f$i.txt; cp a/f$i.txt b/g$i.txt; done")
w8, s8 = make_window(new, ["/tmp/deltest/a", "/tmp/deltest/b"])
s8.run_button_clicked(None)
wait_idle(s8)
check(len(s8.third_box.file_store) == 2, "two groups before the failing delete")
shown = []
real_show = new.show_message_dialog
new.show_message_dialog = lambda parent, text, secondary="", details="", warning=False, info=False: shown.append((text, details, warning))
real_remove = os.remove
def failing_remove(path):
    if path.endswith("g1.txt"):
        raise PermissionError("locked by another process")
    real_remove(path)
os.remove = failing_remove
Gtk_MD2 = new.Gtk.MessageDialog
orig_run2 = Gtk_MD2.run
Gtk_MD2.run = lambda self: Gtk.ResponseType.YES
try:
    s8.third_box.delete_selected_clicked(None)
    wait_op(s8.third_box)
finally:
    Gtk_MD2.run = orig_run2
    os.remove = real_remove
    new.show_message_dialog = real_show
pump(0.1)
check(shown and shown[0][0] == "Deleted 1 file" and shown[0][2] is True and "g1.txt" in shown[0][1] and "locked by another process" in shown[0][1],
      f"failed delete reported in GUI: {shown[:1]}")
check(len(s8.third_box.file_store) == 1, f"only the group with the failed file stays listed ({len(s8.third_box.file_store)})")
check(os.path.exists("/tmp/deltest/b/g1.txt") and not os.path.exists("/tmp/deltest/b/g2.txt"), "g1 kept on disk, g2 deleted")
w8.destroy(); pump(0.1)

print("\nFAILURES:", failures if failures else "none", flush=True)
sys.exit(1 if failures else 0)
