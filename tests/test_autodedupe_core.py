"""Tests for auto-dedupe: safety checks, snapshots, dedupe runs, the watcher, and the service files.

usage: python3 tests/test_autodedupe_core.py autodedupe/
Needs jdupes on PATH for the dedupe runs.
"""
import importlib.machinery, importlib.util, os, shutil, subprocess, sys, tempfile, time

AD = os.path.abspath(sys.argv[1])
sys.path.insert(0, AD)
W = tempfile.mkdtemp(prefix="adtest-")
os.environ["AUTODEDUPE_CONFIG_DIR"] = os.path.join(W, "cfg")
os.environ["AUTODEDUPE_STATE_DIR"] = os.path.join(W, "state")
os.environ["XDG_CONFIG_HOME"] = os.path.join(W, "xdg")
import autodedupe_core as core  # noqa: E402
import autodedupe_service as service  # noqa: E402

loader = importlib.machinery.SourceFileLoader("watcher", os.path.join(AD, "autodedupe-watcher"))
spec = importlib.util.spec_from_loader("watcher", loader)
watcher = importlib.util.module_from_spec(spec); loader.exec_module(watcher)

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c: fails.append(m)

def write(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f: f.write(data)
    return p

def mkdir(p):
    os.makedirs(p, exist_ok=True); return p

def ino(p):
    return os.stat(p).st_ino

def set_mounts(lines):
    path = os.path.join(W, "mounts")
    with open(path, "w") as f: f.write("\n".join(lines) + "\n")
    os.environ["AUTODEDUPE_MOUNTS_FILE"] = path

REAL_MOUNTS = open("/proc/self/mounts").read().splitlines()
def real_mounts():
    os.environ.pop("AUTODEDUPE_MOUNTS_FILE", None)

# ------------------------------------------------------------ settings, config, markers
s = core.clean_settings({"quiet_seconds": "0", "min_size": -5, "exclude": ["a\\b/", "../x", "", 3], "enabled": "yes"})
check(s == {"enabled": True, "quiet_seconds": 1, "min_size": 0, "exclude": ["a/b"]}, "settings are cleaned: %r" % s)
check(core.normalize_rel("./a//b/") == "a/b" and core.normalize_rel("a/../b") == "", "relative paths normalised, .. refused")

# ------------------------------------------------------------ check_target with fake mounts
D = mkdir(os.path.join(W, "plain"))
for line, want_ok, what in [
        ("/dev/sdb1 %s ext4 rw 0 0", True, "ext4 on a local disk"),
        ("/dev/sdb1 %s fuseblk rw 0 0", True, "ntfs-3g (fuseblk) on a local disk"),
        ("/dev/sdb1 %s ntfs3 rw 0 0", True, "ntfs3 on a local disk"),
        ("server:/export %s nfs4 rw 0 0", False, "NFS share"),
        ("//server/share %s cifs rw 0 0", False, "SMB/CIFS share"),
        ("user@host:/ %s fuse.sshfs rw 0 0", False, "sshfs mount"),
        ("gdrive: %s fuse.rclone rw 0 0", False, "rclone cloud mount"),
        ("tmpfs %s tmpfs rw 0 0", False, "tmpfs"),
        ("/dev/sdb1 %s vfat rw 0 0", False, "FAT32 stick"),
        ("/dev/sdb1 %s exfat rw 0 0", False, "exFAT stick"),
        ("overlay %s overlay rw 0 0", False, "overlay fs"),
        ("/dev/fuse %s fuse rw 0 0", False, "generic FUSE")]:
    set_mounts(["/dev/vda / ext4 rw 0 0", line % D])
    ok, reason = core.check_target(D)
    check(ok == want_ok, "check_target %s: %s %s" % (what, "allowed" if ok else "refused", reason[:70]))
set_mounts(["/dev/vda / ext4 rw 0 0", "/dev/sdb1 %s vfat rw 0 0" % D])
check("NTFS" in core.check_target(D)[1], "FAT refusal explains how to reformat as NTFS")
SP = mkdir(os.path.join(W, "with space"))
set_mounts(["/dev/vda / ext4 rw 0 0", "//nas/x %s cifs rw 0 0" % SP.replace(" ", "\\040")])
check(not core.check_target(SP)[0], "mount points with escaped spaces are matched")
set_mounts(["/dev/vda / ext4 rw 0 0", "server:/e %s nfs rw 0 0" % W, "/dev/sdc1 %s ext4 rw 0 0" % D])
check(core.check_target(D)[0], "the innermost mount wins (local disk mounted inside an NFS path)")
set_mounts(["/dev/vda / ext4 rw 0 0", "/dev/sdc1 %s ext4 rw 0 0" % D, "server:/e %s nfs rw 0 0" % D])
check(not core.check_target(D)[0], "a later mount over the same point wins")
check(not core.check_target("/run/user/1000/gvfs/smb-share:server=x")[0], "gvfs paths refused")
check(not core.check_target(os.path.join(W, "missing"))[0], "missing folder refused")
set_mounts(["/dev/vda / ext4 rw 0 0"])

# sync clients: markers here, above, inside; folder names; desktop.ini; symlinks
for marker in (".dropbox", ".stfolder", ".sync_abc123.db", ".owncloudsync.log", ".megaignore", ".pcloud"):
    t = mkdir(os.path.join(W, "m" + marker))
    write(os.path.join(t, marker), b"")
    ok, reason = core.check_target(t)
    check(not ok and marker in reason, "marker %s in the folder refused" % marker)
parent = mkdir(os.path.join(W, "syncparent"))
write(os.path.join(parent, ".stfolder"), b"")
child = mkdir(os.path.join(parent, "a", "b"))
ok, reason = core.check_target(child)
check(not ok and "above" in reason, "marker in a parent folder refused: " + reason[:60])
for name in ("OneDrive - Contoso", "Google Drive", "Dropbox", "Nextcloud", "iCloud Drive", "My Drive"):
    t = mkdir(os.path.join(W, name, "photos"))
    check(not core.check_target(t)[0], "inside a folder named %r refused" % name)
t = mkdir(os.path.join(W, "Sync", "x"))
check(core.check_target(t)[0], "'Sync' is only refused right under the home folder")
t = mkdir(os.path.join(W, "deskini"))
write(os.path.join(t, "desktop.ini"), "[.ShellClassInfo]\r\nIconResource=C:\\Program Files\\Microsoft OneDrive\\OneDrive.exe,0\r\n".encode("utf-16"))
check(not core.check_target(t)[0], "desktop.ini pointing at OneDrive (UTF-16) refused")
t = mkdir(os.path.join(W, "deskini2"))
write(os.path.join(t, "desktop.ini"), b"[.ShellClassInfo]\r\nIconResource=shell32.dll,4\r\n")
check(core.check_target(t)[0], "ordinary desktop.ini allowed")
link = os.path.join(W, "link-to-sync")
os.symlink(child, link)
check(not core.check_target(link)[0], "a symlink to a folder under a sync marker is refused")
ok_dir = mkdir(os.path.join(W, "okdir"))
check(core.check_target(ok_dir) == (True, ""), "plain folder allowed")

# snapshot: refusals inside the tree
t = mkdir(os.path.join(W, "inner"))
write(os.path.join(t, "a", "f"), b"1")
write(os.path.join(t, "a", "deep", ".dropbox.cache", "x"), b"1")
try:
    core.snapshot(t); check(False, "marker deep inside should be refused")
except core.TreeRefused as exc:
    check(".dropbox.cache" in str(exc), "marker deep inside the tree refused")
check(core.snapshot(t, exclude=["a/deep"])["files"] == 1, "excluded subfolder is not scanned")
t = mkdir(os.path.join(W, "dirlink"))
os.symlink(ok_dir, os.path.join(t, "elsewhere"))
try:
    core.snapshot(t); check(False, "folder symlink inside should be refused")
except core.TreeRefused as exc:
    check("link to another folder" in str(exc), "a link to another folder inside the tree refused")
t = mkdir(os.path.join(W, "filelink"))
write(os.path.join(t, "real"), b"abc")
os.symlink(os.path.join(t, "real"), os.path.join(t, "alias"))
check(core.snapshot(t)["files"] == 1, "file symlinks are skipped, not refused")

# snapshot signature
t = mkdir(os.path.join(W, "sig"))
write(os.path.join(t, "a"), b"1234")
s1 = core.snapshot(t)["sig"]
check(core.snapshot(t)["sig"] == s1, "signature stable when nothing changes")
write(os.path.join(t, "b"), b"1234")
s2 = core.snapshot(t)["sig"]
os.utime(os.path.join(t, "b"), ns=(1, 1))
s3 = core.snapshot(t)["sig"]
os.rename(os.path.join(t, "b"), os.path.join(t, "c"))
s4 = core.snapshot(t)["sig"]
check(len({tuple(s1), tuple(s2), tuple(s3), tuple(s4)}) == 4, "signature changes on add, touch and rename")

# ------------------------------------------------------------ Windows branches, mocked
real_info, real_roots, real_win = core.windows_drive_info, core.windows_sync_roots, core.IS_WINDOWS
core.IS_WINDOWS = True
try:
    check(not core.check_target("\\\\server\\share\\x")[0], "Windows: UNC path refused")
    for info, want, what in [((core.DRIVE_REMOTE, "NTFS", ""), False, "mapped network drive"),
                             ((core.DRIVE_FIXED, "FAT32", ""), False, "FAT32 drive (and Google Drive's virtual drive)"),
                             ((core.DRIVE_REMOVABLE, "exFAT", ""), False, "exFAT stick"),
                             ((core.DRIVE_CDROM, "UDF", ""), False, "CD drive"),
                             ((core.DRIVE_FIXED, "GoogleDriveFS", ""), False, "unknown file system"),
                             ((core.DRIVE_REMOVABLE, "NTFS", ""), True, "NTFS stick"),
                             ((core.DRIVE_FIXED, "ReFS", ""), True, "ReFS drive")]:
        core.windows_drive_info = lambda root, info=info: info
        core.windows_sync_roots = lambda: []
        ok, reason = core.check_target(ok_dir)
        check(ok == want, "Windows: %s %s" % (what, "allowed" if ok else "refused"))
    core.windows_drive_info = lambda root: (core.DRIVE_FIXED, "NTFS", "")
    core.windows_sync_roots = lambda: [W]
    check(not core.check_target(ok_dir)[0], "Windows: folder inside a Cloud Files sync root refused")
    core.windows_sync_roots = lambda: [os.path.join(ok_dir, "sub")]
    check(not core.check_target(ok_dir)[0], "Windows: folder holding a sync root refused")
    core.windows_sync_roots = lambda: []
    os.environ["OneDriveCommercial"] = W
    check(not core.check_target(ok_dir)[0], "Windows: folder inside %OneDriveCommercial% refused")
    del os.environ["OneDriveCommercial"]
    check(core.check_target(ok_dir)[0], "Windows: plain NTFS folder allowed")
finally:
    core.windows_drive_info, core.windows_sync_roots, core.IS_WINDOWS = real_info, real_roots, real_win

# cloud placeholder attribute, via a fake stat result
class FakeEntry:
    def __init__(self, e, attrs): self.e, self.attrs, self.name, self.path = e, attrs, e.name, e.path
    def stat(self, follow_symlinks=True):
        st = self.e.stat(follow_symlinks=follow_symlinks)
        class S: pass
        s = S(); s.st_size, s.st_mtime_ns, s.st_dev, s.st_ino = st.st_size, st.st_mtime_ns, st.st_dev, st.st_ino
        s.st_file_attributes = self.attrs; return s
    def is_symlink(self): return self.e.is_symlink()
    def is_dir(self, follow_symlinks=True): return self.e.is_dir(follow_symlinks=follow_symlinks)
    def is_file(self, follow_symlinks=True): return self.e.is_file(follow_symlinks=follow_symlinks)
class FakeScandir:
    def __init__(self, path, attrs): self.it, self.attrs = real_scandir(path), attrs
    def __enter__(self): return self
    def __exit__(self, *a): self.it.close()
    def __iter__(self): return (FakeEntry(e, self.attrs) for e in self.it)
real_scandir = core.os.scandir
t = mkdir(os.path.join(W, "placeholder"))
write(os.path.join(t, "f"), b"x")
core.os.scandir = lambda p: FakeScandir(p, core.FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS)
try:
    core.snapshot(t); check(False, "placeholder should be refused")
except core.TreeRefused:
    check(True, "Windows cloud placeholder file (RECALL_ON_DATA_ACCESS) refused")
finally:
    core.os.scandir = real_scandir

# ------------------------------------------------------------ jdupes inputs
t = mkdir(os.path.join(W, "inputs"))
for p in ("a/1", "b/keep/2", "b/skip/3", "b/4", "c", ".autodedupe", ".Trash-1000/x", "System Volume Information/y"):
    write(os.path.join(t, p), b"x")
flat, deep = core.jdupes_inputs(t, ["b/skip"])
rel = lambda ps: sorted(os.path.relpath(p, t) for p in ps)
check(rel(flat) == [".", "b"] and rel(deep) == ["a", "b/keep"], "jdupes inputs: flat %r deep %r" % (rel(flat), rel(deep)))
cmd = core.jdupes_command("jdupes", ["/r"], ["/r/a"])
check(cmd == ["jdupes", "-q", "-1", "-0", "-o", "time", "/r", "-R", "/r/a"], "jdupes command: %r" % cmd)
check(core.parse_jdupes_null(b"a/1\0b/x\ny\0\0c\0d\0") == [["a/1", "b/x\ny"], ["c", "d"]], "NUL output parsed, newline in a name kept")

# ------------------------------------------------------------ lock
lk = core.Lock("t1")
check(lk.acquire() and not core.Lock("t1").acquire(), "a second lock on one target fails")
lk.release()
with open(core.Lock("t2").path, "w") as f: f.write("999999")
check(core.Lock("t2").acquire(), "a lock left by a dead process is taken over")

# ------------------------------------------------------------ end to end
real_mounts()
HAVE_JDUPES = core.find_jdupes() is not None
check(HAVE_JDUPES, "jdupes found on PATH")
data = os.urandom(20000)
F = mkdir(os.path.join(W, "e2e"))
write(os.path.join(F, "a", "one.bin"), data)
write(os.path.join(F, "b", "two.bin"), data)
write(os.path.join(F, "b", "three.bin"), data)
write(os.path.join(F, "skip", "four.bin"), data)
write(os.path.join(F, "small1"), b"tiny")
write(os.path.join(F, "small2"), b"tiny")
OUT = mkdir(os.path.join(W, "unregistered"))
write(os.path.join(OUT, "five.bin"), data)
write(os.path.join(OUT, "six.bin"), data)
tid, reason = core.add_folder(F, {"exclude": ["skip"], "min_size": 100})
check(tid is not None, "add_folder accepts a plain folder: %s" % reason)
check(core.add_folder(F)[0] is None, "the same folder can't be added twice")
check(core.add_folder(os.path.join(F, "a"))[0] is None, "a folder inside a listed folder can't be added")
check(core.add_folder(os.path.join(W, "m.dropbox"))[0] is None, "add_folder refuses a Dropbox folder")
check(core.load_config()["folders"][0]["exclude"] == ["skip"], "folder settings saved in the config")
t = [x for x in core.discover_targets() if x["id"] == tid][0]
r = core.dedupe(t)
check(r["ok"] and r["files_linked"] == 2 and r["bytes_saved"] == 40000, "dedupe links 2 copies, saves 40000 bytes: %r" % {k: v for k, v in r.items() if k != "snapshot"})
check(ino(os.path.join(F, "a", "one.bin")) == ino(os.path.join(F, "b", "two.bin")) == ino(os.path.join(F, "b", "three.bin")), "copies are now the same file")
check(os.stat(os.path.join(F, "a", "one.bin")).st_nlink == 3, "link count is 3")
check(open(os.path.join(F, "b", "three.bin"), "rb").read() == data, "contents intact")
check(ino(os.path.join(F, "skip", "four.bin")) != ino(os.path.join(F, "a", "one.bin")), "excluded folder left alone")
check(ino(os.path.join(F, "small1")) != ino(os.path.join(F, "small2")), "files under the minimum size left alone")
check(ino(os.path.join(OUT, "five.bin")) != ino(os.path.join(OUT, "six.bin")), "unregistered folder untouched")
r2 = core.dedupe(t)
check(r2["ok"] and r2["files_linked"] == 0, "a second run changes nothing")
write(os.path.join(F, "b", ".stfolder"), b"")
r3 = core.dedupe(t)
check(not r3["ok"] and r3.get("refused"), "dedupe re-checks and refuses once a sync marker appears")
os.unlink(os.path.join(F, "b", ".stfolder"))

# ------------------------------------------------------------ watcher loop with a fake clock
clock = [1000.0]
w = watcher.Watcher(poll=0, min_scan=0, clock=lambda: clock[0])
G = mkdir(os.path.join(W, "watched"))
gid, _ = core.add_folder(G, {"quiet_seconds": 10})
def gstate(): return core.read_status(gid).get("state")
w.step()
check(gstate() == "waiting", "new target waits for its quiet period first")
clock[0] += 11; w.step()
check(core.read_status(gid).get("last_run"), "new target is deduped once after its quiet period")
check(gstate() == "watching", "then it is watching")
write(os.path.join(G, "x1"), data)
clock[0] += 1; w.step()
check(gstate() == "waiting", "a change starts the wait")
write(os.path.join(G, "x2"), data)   # still copying
clock[0] += 6; w.step()
clock[0] += 6; w.step()              # 12 s after first change, but only 6 s after the last
check(ino(os.path.join(G, "x1")) != ino(os.path.join(G, "x2")), "no run while writes keep coming")
clock[0] += 5; w.step()
check(ino(os.path.join(G, "x1")) == ino(os.path.join(G, "x2")), "duplicates linked once writes stopped for the quiet period")
check(gstate() == "watching" and core.read_status(gid).get("last_linked") == 1, "status records the run")
clock[0] += 1; w.step()
check(gstate() == "watching", "its own links don't trigger another wait")
# pause
core.set_paused(True)
write(os.path.join(G, "x3"), data)
clock[0] += 1; w.step(); clock[0] += 30; w.step()
check(gstate() == "paused" and ino(os.path.join(G, "x3")) != ino(os.path.join(G, "x1")), "paused: nothing is deduped")
# a request runs even when paused, without waiting
core.request_run(gid)
clock[0] += 0.1; w.step()
check(ino(os.path.join(G, "x3")) == ino(os.path.join(G, "x1")), "a run request works at once, even when paused")
core.set_paused(False)
# re-check refuses each run
write(os.path.join(G, "x4"), data)
mkdir(os.path.join(G, "sub")); write(os.path.join(G, ".dropbox"), b"")
clock[0] += 1; w.step(); clock[0] += 11; w.step()
check(gstate() == "refused" and ino(os.path.join(G, "x4")) != ino(os.path.join(G, "x1")), "watcher refuses a folder that became synced")
check(core.overall_state(core.all_statuses(), {"running": True}, False)[0] == "problem", "tray state shows a problem")
os.unlink(os.path.join(G, ".dropbox"))
clock[0] += 31; w.step(); clock[0] += 11; w.step()
check(gstate() == "watching" and ino(os.path.join(G, "x4")) == ino(os.path.join(G, "x1")), "once the marker is gone, it runs again")
# a disabled target
core.update_folder(gid, {"enabled": False, "quiet_seconds": 10})
clock[0] += 1; w.step()
check(gstate() == "off", "disabled target shows 'off'")
core.remove_folder(gid)
check(core.read_status(gid) == {}, "removing a folder removes its status")

# ------------------------------------------------------------ drives (marker on the drive)
MEDIA = mkdir(os.path.join(W, "media"))
STICK = mkdir(os.path.join(MEDIA, "STICK"))
FATS = mkdir(os.path.join(MEDIA, "FATSTICK"))
core.LINUX_DRIVE_MOUNT_ROOTS = (MEDIA + "/",)
set_mounts(["/dev/vda / ext4 rw 0 0", "/dev/sdz1 %s ntfs3 rw 0 0" % STICK, "/dev/sdy1 %s vfat rw 0 0" % FATS,
            "//nas/share %s/NAS cifs rw 0 0" % MEDIA])
drives = {d["label"]: d for d in core.list_drives()}
check(set(drives) == {"STICK", "FATSTICK"}, "list_drives shows local drives only: %r" % sorted(drives))
did, reason = core.setup_drive(FATS)
check(did is None and "NTFS" in reason, "FAT stick refused with NTFS instructions")
did, reason = core.setup_drive(STICK, {"quiet_seconds": 5}, label="My stick")
check(did and os.path.isfile(os.path.join(STICK, ".autodedupe")), "drive set up: marker written")
m = core.read_marker(STICK)
check(m["id"] == did and m["quiet_seconds"] == 5 and m["label"] == "My stick", "marker holds id, label and settings")
write(os.path.join(STICK, "p", "a.jpg"), data); write(os.path.join(STICK, "q", "b.jpg"), data)
drv = [t for t in core.discover_targets() if t["id"] == did]
check(drv and drv[0]["kind"] == "drive" and drv[0]["mounted"] and drv[0]["name"] == "My stick", "drive target discovered")
r = core.dedupe(drv[0])
check(r["ok"] and ino(os.path.join(STICK, "p", "a.jpg")) == ino(os.path.join(STICK, "q", "b.jpg")), "drive deduped")
check(os.path.isfile(os.path.join(STICK, ".autodedupe")) and os.stat(os.path.join(STICK, ".autodedupe")).st_nlink == 1, "marker itself never linked")
# a hand-made, empty marker on another drive gets an id
OTHER = mkdir(os.path.join(MEDIA, "OTHER"))
set_mounts(["/dev/vda / ext4 rw 0 0", "/dev/sdz1 %s ntfs3 rw 0 0" % STICK, "/dev/sdx1 %s ext4 rw 0 0" % OTHER])
write(os.path.join(OTHER, ".autodedupe"), b"")
ts = {t["name"]: t for t in core.discover_targets()}
check("OTHER" in ts and core.read_marker(OTHER)["id"] == ts["OTHER"]["id"], "an empty marker made by hand works and gets an id")
# unplugged
set_mounts(["/dev/vda / ext4 rw 0 0"])
gone = [t for t in core.discover_targets() if t["id"] == did]
check(gone and not gone[0]["mounted"], "unplugged drive is listed as not mounted")
core.remove_drive(did)
check(not [t for t in core.discover_targets() if t["id"] == did], "removed drive is forgotten")
real_mounts()

# ------------------------------------------------------------ overall state
st = {"a": {"state": "watching", "total_saved": 2048, "last_run": time.time(), "name": "a"}}
check(core.overall_state(st, {"running": True}, False)[0] == "idle", "idle state")
check(core.overall_state(st, {"running": True}, True)[0] == "paused", "paused state")
check(core.overall_state(st, {"running": False}, False)[0] == "stopped", "stopped state")
check(core.overall_state({"a": {"state": "deduping"}}, {"running": True}, False)[0] == "busy", "busy state")
check("2.0 KB" in core.overall_state(st, {"running": True}, False)[1], "tooltip shows space saved")

# ------------------------------------------------------------ service files (no systemd in this container)
unit = service.unit_text()
check("ExecStart=" in unit and "autodedupe-watcher" in unit and "Restart=on-failure" in unit, "systemd unit text")
service.set_tray_autostart(True)
check(service.tray_autostart_installed() and "autodedupe-tray" in open(service.autostart_path("autodedupe-tray")).read(), "tray autostart entry written")
service.set_tray_autostart(False)
check(not service.tray_autostart_installed(), "tray autostart entry removed")
os.unlink(core.watcher_status_path())   # the in-process watcher above left its heartbeat
if not service.has_systemd():
    check(service.install_watcher() is None, "install without systemd: autostart entry + start")
    check(service.watcher_installed(), "watcher shows as installed")
    deadline = time.time() + 10
    while time.time() < deadline and not core.watcher_info()["running"]:
        time.sleep(0.2)
    check(core.watcher_info()["running"], "installed watcher is running (heartbeat seen)")
    pid = core.watcher_info().get("pid", 0)
    check(pid != os.getpid(), "the heartbeat is the background watcher's")
    service.uninstall_watcher()
    deadline = time.time() + 10
    while time.time() < deadline and core.pid_alive(pid):
        time.sleep(0.2)
    check(not core.pid_alive(pid) and not service.watcher_installed(), "uninstall stops the watcher and removes the entry")

# --once from the command line
H = mkdir(os.path.join(W, "cli"))
write(os.path.join(H, "1"), data); write(os.path.join(H, "2"), data)
core.add_folder(H)
p = subprocess.run([sys.executable, os.path.join(AD, "autodedupe-watcher"), "--once", H], capture_output=True, text=True)
check(p.returncode == 0 and ino(os.path.join(H, "1")) == ino(os.path.join(H, "2")), "--once dedupes a target: %s" % p.stdout.strip())
p = subprocess.run([sys.executable, os.path.join(AD, "autodedupe-watcher"), "--once", OUT], capture_output=True, text=True)
check(p.returncode == 2, "--once refuses a path that is not a target")

shutil.rmtree(W, ignore_errors=True)
print("\n%d failures" % len(fails))
sys.exit(1 if fails else 0)
