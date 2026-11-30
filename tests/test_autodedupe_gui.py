"""GUI tests for the auto-dedupe manager window and tray icon. Run under Xvfb:

    xvfb-run -a python3 tests/test_autodedupe_gui.py autodedupe/ [screenshot.png]
"""
import importlib.machinery, importlib.util, os, shutil, subprocess, sys, tempfile, time

AD = os.path.abspath(sys.argv[1])
SHOT = sys.argv[2] if len(sys.argv) > 2 else None
sys.path.insert(0, AD)
W = tempfile.mkdtemp(prefix="adgui-")
os.environ["AUTODEDUPE_CONFIG_DIR"] = os.path.join(W, "cfg")
os.environ["AUTODEDUPE_STATE_DIR"] = os.path.join(W, "state")
os.environ["XDG_CONFIG_HOME"] = os.path.join(W, "xdg")
import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402
import autodedupe_core as core  # noqa: E402


def load(name):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), os.path.join(AD, name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    m = importlib.util.module_from_spec(spec); loader.exec_module(m); return m

mgr = load("autodedupe-manager")
tray_mod = load("autodedupe-tray")

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c: fails.append(m)

def pump(seconds=0.1):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        time.sleep(0.01)

def write(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f: f.write(data)

# dialogs would block; record them instead
shown, spawned = [], []
mgr.message = lambda parent, text, secondary="", kind=None: shown.append((text, secondary))
mgr.confirm = lambda parent, text, secondary, ok: (shown.append((text, secondary)), True)[1]
real_spawn = core.spawn_detached
core.spawn_detached = lambda args: (spawned.append(args), None)[1]

app = mgr.ManagerApp()
app.register(None)
win = mgr.ManagerWindow(app)
win.show_all()
pump(0.3)
check(len(win.store) == 0 and not win.remove_btn.get_sensitive(), "starts empty, Remove disabled")
check("not running" in win.service_label.get_text(), "service label says the watcher isn't running")

# add a plain folder
data = os.urandom(10000)
F = os.path.join(W, "Photos")
write(os.path.join(F, "a.jpg"), data); write(os.path.join(F, "copy", "a.jpg"), data)
tid = win.add_folder_path(F)
pump(0.1)
check(tid and len(win.store) == 1 and win.store[0][mgr.C_NAME] == "Photos", "folder added to the list")
check(win.selected_id() == tid and win.loaded_id == tid, "new folder selected and its settings shown")
check(win.run_btn.get_sensitive() and win.remove_btn.get_sensitive(), "Run now and Remove enabled")

# refused folders show the reason
D = os.path.join(W, "Dropbox", "work"); os.makedirs(D)
shown.clear()
check(win.add_folder_path(D) is None and shown and "cloud" in shown[0][1], "cloud folder refused with a reason: %s" % (shown[0][1][:60] if shown else ""))
S = os.path.join(W, "synced"); write(os.path.join(S, ".stfolder"), b"")
shown.clear()
check(win.add_folder_path(S) is None and shown and "sync" in shown[0][1].lower(), "Syncthing folder refused")
check(len(win.store) == 1, "refused folders are not listed")

# edit settings
win.enabled_chk.set_active(True)
win.quiet_spin.set_value(7)
win.minsize_spin.set_value(4)
win.exclude_view.get_buffer().set_text("copy\n\n  raw/ \n")
win.apply_btn.clicked()
pump(0.1)
f = core.load_config()["folders"][0]
check(f["quiet_seconds"] == 7 and f["min_size"] == 4096 and f["exclude"] == ["copy", "raw"], "settings saved: %r" % {k: f[k] for k in ("quiet_seconds", "min_size", "exclude")})

# run now without a watcher: starts a one-off run
win.run_btn.clicked()
pump(0.1)
check(spawned and spawned[-1][-2:] == ["--once", os.path.abspath(F)] and "autodedupe-watcher" in spawned[-1][-3], "Run now starts the watcher once: %r" % (spawned[-1][-3:] if spawned else None))
check("Deduping" in win.store[0][mgr.C_STATUS], "status shows deduping")
# run it for real and see the status update
core.spawn_detached = real_spawn
core.update_folder(tid, {"exclude": [], "quiet_seconds": 7})
subprocess.run([sys.executable, os.path.join(AD, "autodedupe-watcher"), "--once", F], check=False)
win.refresh(); win.load_settings(tid); pump(0.1)
check(win.store[0][mgr.C_STATUS] == "Watching" and win.store[0][mgr.C_SAVED] == "9.8 KB", "status after a run: %r, %r" % (win.store[0][mgr.C_STATUS], win.store[0][mgr.C_SAVED]))
check("1 files linked" in win.detail_label.get_text(), "detail shows the last run")
core.spawn_detached = lambda args: (spawned.append(args), None)[1]

# a refused state is shown in the list
core.write_status(tid, state="refused", detail="This folder is synced by a cloud or sync app (found .dropbox).")
win.refresh(); pump(0.1)
check(win.store[0][mgr.C_STATUS].startswith("Refused: This folder is synced"), "refusal reason shown in the list")
core.write_status(tid, state="watching", detail="")

# pause and tray autostart
win.pause_chk.set_active(True); pump(0.05)
check(core.load_config()["paused"], "Paused tick box pauses")
win.pause_chk.set_active(False); pump(0.05)
check(not core.load_config()["paused"], "and resumes")
spawned.clear()
win.tray_chk.set_active(True); pump(0.05)
check(os.path.isfile(os.path.join(W, "xdg", "autostart", "autodedupe-tray.desktop")) and spawned and "autodedupe-tray" in spawned[-1][-1], "tray at login: autostart entry written and tray started")
win.tray_chk.set_active(False); pump(0.05)
check(not os.path.exists(os.path.join(W, "xdg", "autostart", "autodedupe-tray.desktop")), "tray autostart removed")

# drive picker lists only local drives with a verdict
MEDIA = os.path.join(W, "media"); STICK = os.path.join(MEDIA, "STICK"); FAT = os.path.join(MEDIA, "OLDSTICK")
os.makedirs(STICK); os.makedirs(FAT)
with open(os.path.join(W, "mounts"), "w") as fm:
    fm.write("/dev/vda / ext4 rw 0 0\n/dev/sdz1 %s ntfs3 rw 0 0\n/dev/sdy1 %s vfat rw 0 0\n" % (STICK, FAT))
os.environ["AUTODEDUPE_MOUNTS_FILE"] = os.path.join(W, "mounts")
core.LINUX_DRIVE_MOUNT_ROOTS = (MEDIA + "/",)
picker = mgr.DrivePicker(win)
rows = {r[1]: (r[2], r[3], r[4]) for r in picker.store}
check(rows.get("STICK") == ("ntfs3", "Can be used", True) and rows.get("OLDSTICK", ("",))[1:] == ("Can't be used", False), "drive picker verdicts: %r" % rows)
for r in picker.store:
    if r[1] == "OLDSTICK":
        picker.view.get_selection().select_iter(r.iter)
check("NTFS" in picker.reason.get_text() and not picker.get_widget_for_response(Gtk.ResponseType.OK).get_sensitive(), "FAT stick: reason shown, Set up disabled")
picker.destroy()
did, _ = core.setup_drive(STICK, label="STICK")
win.refresh(); pump(0.1)
kinds = sorted((r[mgr.C_NAME], r[mgr.C_KIND]) for r in win.store)
check(kinds == [("Photos", "Folder"), ("STICK", "Drive")], "drive appears in the list: %r" % kinds)
win.select(did); pump(0.05)
win.quiet_spin.set_value(12); win.apply_btn.clicked(); pump(0.05)
check(core.read_marker(STICK)["quiet_seconds"] == 12, "drive settings saved to its marker")
if SHOT:
    win.resize(1000, 620); pump(0.5)
    subprocess.run(["import", "-window", "root", SHOT], check=False)
# unplugged drive: listed, settings locked
with open(os.path.join(W, "mounts"), "w") as fm:
    fm.write("/dev/vda / ext4 rw 0 0\n")
win.refresh(); win.select(did); win.load_settings(did); pump(0.1)
row = [r for r in win.store if r[mgr.C_ID] == did][0]
check(row[mgr.C_STATUS] == "Not mounted" and not win.apply_btn.get_sensitive() and not win.run_btn.get_sensitive(), "unplugged drive: Not mounted, settings and Run disabled")
# remove the folder
win.select(tid); pump(0.05)
win.remove_btn.clicked(); pump(0.1)
check([r[mgr.C_NAME] for r in win.store] == ["STICK"] and core.load_config()["folders"] == [], "Remove takes the folder off the list")
check(os.path.isfile(os.path.join(F, "a.jpg")), "Remove leaves the files alone")
win.destroy()

# ------------------------------------------------------------ tray
spawned.clear()
tray = tray_mod.Tray(None, launcher=lambda args: (spawned.append(args), None)[1])
check(tray.status_icon is not None, "tray falls back to Gtk.StatusIcon")
check(tray.state == "stopped" and "not running" in tray.tooltip, "tray shows the watcher isn't running: %s" % tray.tooltip[:50])
tray.open_item.activate()
check(spawned and "autodedupe-manager" in spawned[-1][-1], "Open manager starts the manager")
tray.run_item.activate()
check(spawned[-1][-1] == "--run-all", "Dedupe all now without a watcher starts a one-off run of all")
tray.pause_item.set_active(True)
check(core.load_config()["paused"], "Pause watching pauses")
tray.pause_item.set_active(False)
check(not core.load_config()["paused"], "unticking resumes")
core.write_json(core.watcher_status_path(), {"pid": os.getpid(), "heartbeat": time.time()})
tray.run_all()
check(any(core.take_requests()) and spawned[-1][-1] == "--run-all" and len([s for s in spawned if s[-1] == "--run-all"]) == 1, "with a watcher running, Dedupe all now sends a request")
tray.refresh()
check(tray.state in ("idle", "problem"), "with a watcher running the icon is no longer 'stopped': %s" % tray.state)
ind_mod = tray_mod.load_indicator()
if ind_mod is not None:
    t2 = tray_mod.Tray(ind_mod, launcher=lambda args: None)
    check(t2.indicator is not None and t2.status_item.get_label(), "AppIndicator backend works: %s" % t2.status_item.get_label()[:40])
else:
    print("SKIP no AppIndicator library installed")

shutil.rmtree(W, ignore_errors=True)
print("\n%d failures" % len(fails))
sys.exit(1 if fails else 0)
