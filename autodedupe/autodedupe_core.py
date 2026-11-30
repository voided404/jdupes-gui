"""Shared logic for auto-dedupe: targets, safety checks, snapshots, and running jdupes.

An auto-dedupe target is a drive or a folder. Once writes to it have stopped for a
while, duplicate files in it are replaced by hard links to one copy (jdupes -L).

- A *drive* target has a marker file, MARKER_NAME, at its root. The marker holds the
  target's settings as JSON and travels with the drive, so any computer that runs the
  watcher picks it up wherever the drive is mounted.
- A *folder* target is listed in this computer's config file.

Every target must be plain local storage. check_target() refuses network shares,
cloud-sync folders and anything else it cannot confirm, and it runs again before
every dedupe, because a folder can start syncing later.

The GUI, the tray icon and the watcher talk to each other only through files: the
config file, the markers, the per-target status files and run requests.

Standard library only, so the watcher runs without GTK.
"""
import fnmatch
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
import zlib

IS_WINDOWS = sys.platform == "win32"
SUBPROCESS_KW = {"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WINDOWS else {}

MARKER_NAME = ".autodedupe"
APP_NAME = "autodedupe"

DEFAULT_SETTINGS = {
    "enabled": True,
    "quiet_seconds": 30,   # writes must have stopped this long before a run
    "min_size": 0,         # bytes; smaller files are left alone (0 = any size)
    "exclude": [],         # paths relative to the target root, "/" separated
}

# Never deduped, at the root of a target.
BUILTIN_EXCLUDES = [MARKER_NAME, "System Volume Information", "$RECYCLE.BIN",
                    "$Recycle.Bin", "RECYCLER", ".Trash-*", ".Trashes", ".fseventsd",
                    ".Spotlight-V100", "lost+found"]

# --- plain-local-storage allowlist
LINUX_OK_FSTYPES = {"ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "ntfs", "ntfs3",
                    "fuseblk", "jfs", "nilfs2", "reiserfs", "bcachefs"}
NO_HARDLINK_FSTYPES = {"vfat", "msdos", "fat", "exfat", "fat32", "umsdos"}
WINDOWS_OK_FS = {"NTFS", "REFS"}

# Files or folders that a sync client leaves in the folders it syncs.
SYNC_MARKER_PATTERNS = [".dropbox", ".dropbox.cache", ".dropbox.attr", ".stfolder",
                        ".sync_*.db", "._sync_*.db", ".owncloudsync.log",
                        ".nextcloudsync.log", ".megaignore", ".debris", ".pcloud",
                        ".insync", ".sync", ".tmp.drivedownload", ".tmp.driveupload",
                        ".icloud", ".sync-exclude.lst", ".SynologyWorkingDirectory",
                        ".box_sync", ".odrive", ".odrive-agent", ".spideroak"]
# Folder names that cloud clients use. A target is refused if it or any folder
# above it has one of these names.
SYNC_FOLDER_PATTERNS = ["OneDrive", "OneDrive - *", "OneDrive-*", "Google Drive",
                        "GoogleDrive", "My Drive", "Shared drives", "Dropbox",
                        "Dropbox (*)", "Nextcloud", "ownCloud", "pCloud Drive",
                        "pCloudDrive", "iCloud Drive", "iCloudDrive", "MEGA", "MEGAsync",
                        "MEGAsync Downloads", "Box", "Box Sync", "Sync", "SynologyDrive",
                        "Tresorit", "SpiderOak Hive", "Proton Drive", "Yandex.Disk",
                        "Mobile Documents"]
# Names that are common words, so they are only refused right under the home folder.
SYNC_FOLDER_HOME_ONLY = {"Box", "Sync", "MEGA"}
DESKTOP_INI_PROVIDERS = re.compile(r"onedrive|googledrive|google drive|dropbox|box\s*drive|"
                                   r"icloud|nextcloud|owncloud|pcloud|mega", re.I)

# Windows file attributes that mean "this is a cloud file", or a link elsewhere.
FILE_ATTRIBUTE_REPARSE_POINT = 0x400
FILE_ATTRIBUTE_OFFLINE = 0x1000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x40000
FILE_ATTRIBUTE_PINNED = 0x80000
FILE_ATTRIBUTE_UNPINNED = 0x100000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000
CLOUD_ATTRIBUTES = (FILE_ATTRIBUTE_OFFLINE | FILE_ATTRIBUTE_RECALL_ON_OPEN |
                    FILE_ATTRIBUTE_PINNED | FILE_ATTRIBUTE_UNPINNED |
                    FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS)

DRIVE_REMOVABLE, DRIVE_FIXED, DRIVE_REMOTE, DRIVE_CDROM, DRIVE_RAMDISK = 2, 3, 4, 5, 6

# Linux places where removable drives are mounted.
LINUX_DRIVE_MOUNT_ROOTS = ("/media/", "/run/media/", "/mnt/")

NTFS_HELP = ("Hard links need NTFS on a drive used with both Linux and Windows. "
             "Back up the drive, then reformat it as NTFS: on Windows, right-click the "
             "drive in File Explorer and choose Format, File system: NTFS. On Linux, "
             "unmount it and run: sudo mkfs.ntfs -f -L STICK /dev/sdX1 (check the device "
             "name with lsblk first; this erases the drive).")


# ---------------------------------------------------------------- locations

def config_dir():
    if os.environ.get("AUTODEDUPE_CONFIG_DIR"):
        return os.environ["AUTODEDUPE_CONFIG_DIR"]
    if IS_WINDOWS:
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, APP_NAME)


def state_dir():
    if os.environ.get("AUTODEDUPE_STATE_DIR"):
        return os.environ["AUTODEDUPE_STATE_DIR"]
    if IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(base, APP_NAME)


def config_path():
    return os.path.join(config_dir(), "config.json")


def status_dir():
    return os.path.join(state_dir(), "status")


def requests_dir():
    return os.path.join(state_dir(), "requests")


def locks_dir():
    return os.path.join(state_dir(), "locks")


def log_path():
    return os.path.join(state_dir(), "autodedupe.log")


def watcher_status_path():
    return os.path.join(state_dir(), "watcher.json")


def log(message):
    """Append a line to the log file; never fails."""
    line = "%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), message)
    try:
        os.makedirs(state_dir(), exist_ok=True)
        with open(log_path(), "a", encoding="utf-8", errors="replace") as f:
            f.write(line)
    except OSError:
        pass


# ---------------------------------------------------------------- JSON files

def read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    """Write atomically: a temp file in the same folder, then rename over."""
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def clean_settings(raw):
    """Settings with defaults filled in and bad values replaced."""
    s = dict(DEFAULT_SETTINGS)
    raw = raw if isinstance(raw, dict) else {}
    if isinstance(raw.get("enabled"), bool):
        s["enabled"] = raw["enabled"]
    for key, low in (("quiet_seconds", 1), ("min_size", 0)):
        try:
            value = int(raw.get(key, s[key]))
            s[key] = max(low, value)
        except (TypeError, ValueError):
            pass
    ex = raw.get("exclude", [])
    if isinstance(ex, list):
        s["exclude"] = [normalize_rel(e) for e in ex if isinstance(e, str) and normalize_rel(e)]
    return s


def normalize_rel(rel):
    rel = rel.strip().replace("\\", "/").strip("/")
    parts = [p for p in rel.split("/") if p and p != "."]
    if ".." in parts:
        return ""
    return "/".join(parts)


# ---------------------------------------------------------------- config

def load_config():
    cfg = read_json(config_path(), {}) or {}
    folders = []
    for entry in cfg.get("folders", []) if isinstance(cfg.get("folders"), list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("path"), str):
            item = clean_settings(entry)
            item["path"] = entry["path"]
            item["id"] = entry.get("id") or new_id()
            folders.append(item)
    drives = cfg.get("known_drives") if isinstance(cfg.get("known_drives"), dict) else {}
    return {"paused": bool(cfg.get("paused", False)), "folders": folders, "known_drives": drives}


def save_config(cfg):
    write_json(config_path(), cfg)


def new_id():
    return uuid.uuid4().hex[:12]


def set_paused(paused):
    cfg = load_config()
    cfg["paused"] = bool(paused)
    save_config(cfg)


def add_folder(path, settings=None):
    """Register a folder target. Returns (target_id, None) or (None, reason)."""
    path = os.path.abspath(path)
    ok, reason = check_target(path)
    if not ok:
        return None, reason
    cfg = load_config()
    real = os.path.realpath(path)
    for f in cfg["folders"]:
        if os.path.realpath(f["path"]) == real:
            return None, "This folder is already in the list."
    for f in cfg["folders"]:
        other = os.path.realpath(f["path"])
        if is_within(real, other) or is_within(other, real):
            return None, "This folder overlaps a folder already in the list: %s" % f["path"]
    item = clean_settings(settings or {})
    item["path"] = path
    item["id"] = new_id()
    cfg["folders"].append(item)
    save_config(cfg)
    return item["id"], None


def update_folder(target_id, settings):
    cfg = load_config()
    for f in cfg["folders"]:
        if f["id"] == target_id:
            f.update(clean_settings(settings))
            save_config(cfg)
            return True
    return False


def remove_folder(target_id):
    cfg = load_config()
    before = len(cfg["folders"])
    cfg["folders"] = [f for f in cfg["folders"] if f["id"] != target_id]
    save_config(cfg)
    remove_status(target_id)
    return len(cfg["folders"]) != before


# ---------------------------------------------------------------- drive markers

def marker_path(root):
    return os.path.join(root, MARKER_NAME)


def read_marker(root):
    raw = read_json(marker_path(root))
    if raw is None:
        if os.path.isfile(marker_path(root)):
            raw = {}       # empty or hand-made marker: use the defaults
        else:
            return None
    s = clean_settings(raw)
    s["id"] = raw.get("id") if isinstance(raw.get("id"), str) and raw.get("id") else None
    s["label"] = raw.get("label") if isinstance(raw.get("label"), str) else ""
    return s


def write_marker(root, settings, target_id=None, label=None):
    old = read_marker(root) or {}
    data = clean_settings(settings)
    data["id"] = target_id or old.get("id") or new_id()
    data["label"] = label if label is not None else old.get("label", "")
    data["about"] = ("This drive is set up for auto-dedupe: duplicate files on it are "
                     "replaced by hard links. Delete this file to turn that off.")
    write_json(marker_path(root), data)
    if IS_WINDOWS:   # hide the marker, as Windows hides other dot-files only by attribute
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(marker_path(root), 0x2)
        except Exception:
            pass
    cfg = load_config()
    cfg["known_drives"][data["id"]] = {"label": data["label"] or os.path.basename(root.rstrip("/\\")) or root,
                                       "last_path": root}
    save_config(cfg)
    return data["id"]


def setup_drive(root, settings=None, label=None):
    """Create a marker on a drive. Returns (target_id, None) or (None, reason)."""
    ok, reason = check_target(root, drive=True)
    if not ok:
        return None, reason
    try:
        return write_marker(root, settings or {}, label=label), None
    except OSError as exc:
        return None, "Could not write %s on the drive: %s" % (MARKER_NAME, exc.strerror or exc)


def remove_drive(target_id, root=None):
    """Turn a drive off: delete its marker if it is mounted, and forget it."""
    if root and os.path.isfile(marker_path(root)):
        os.unlink(marker_path(root))
    cfg = load_config()
    cfg["known_drives"].pop(target_id, None)
    save_config(cfg)
    remove_status(target_id)


# ---------------------------------------------------------------- mounts

def _unescape_mount(field):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def linux_mounts(text=None):
    """List of (source, mount_point, fstype) from /proc/self/mounts."""
    if text is None:
        path = os.environ.get("AUTODEDUPE_MOUNTS_FILE", "/proc/self/mounts")  # tests set this
        try:
            with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
                text = f.read()
        except OSError:
            return []
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            out.append((_unescape_mount(parts[0]), _unescape_mount(parts[1]), parts[2]))
    return out


def is_within(path, folder):
    """True if path is folder or inside it (both already absolute and resolved)."""
    if IS_WINDOWS:
        path, folder = os.path.normcase(path), os.path.normcase(folder)
    if path == folder:
        return True
    folder = folder.rstrip("/\\")
    return path.startswith(folder + os.sep) or (folder == "" and path.startswith(os.sep))


def linux_mount_for(path, mounts):
    """The (source, mount_point, fstype) that holds path: the longest matching mount
    point; later mounts over the same point win."""
    best = None
    for m in mounts:
        mp = m[1]
        if mp == "/" or is_within(path, mp):
            if best is None or len(mp) >= len(best[1]):
                best = m
    return best


def windows_drive_info(root):
    """(drive_type, filesystem_name, label) for a root such as 'E:\\'."""
    import ctypes
    k32 = ctypes.windll.kernel32
    dtype = k32.GetDriveTypeW(ctypes.c_wchar_p(root))
    name = ctypes.create_unicode_buffer(261)
    fs = ctypes.create_unicode_buffer(261)
    ok = k32.GetVolumeInformationW(ctypes.c_wchar_p(root), name, 261, None, None, None, fs, 261)
    return dtype, (fs.value if ok else ""), (name.value if ok else "")


def windows_sync_roots():
    """Folders registered as Cloud Files sync roots (OneDrive, Dropbox, Google Drive...)."""
    roots = []
    try:
        import winreg
    except ImportError:
        return roots
    base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\SyncRootManager"
    try:
        top = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base)
    except OSError:
        return roots
    with top:
        i = 0
        while True:
            try:
                provider = winreg.EnumKey(top, i)
            except OSError:
                break
            i += 1
            try:
                with winreg.OpenKey(top, provider + r"\UserSyncRoots") as k:
                    j = 0
                    while True:
                        try:
                            _sid, value, _t = winreg.EnumValue(k, j)
                        except OSError:
                            break
                        j += 1
                        if isinstance(value, str) and value:
                            roots.append(value)
            except OSError:
                pass
    return roots


def windows_onedrive_folders():
    out = []
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(var):
            out.append(os.environ[var])
    return out


def list_drives():
    """Mounted drives that could be set up: list of dicts with root, label, fstype."""
    drives = []
    if IS_WINDOWS:
        import ctypes
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        sysdrive = (os.environ.get("SystemDrive") or "C:").upper()
        for i in range(26):
            if not mask & (1 << i):
                continue
            letter = chr(65 + i) + ":"
            root = letter + "\\"
            try:
                dtype, fs, label = windows_drive_info(root)
            except OSError:
                continue
            if dtype not in (DRIVE_REMOVABLE, DRIVE_FIXED) or letter == sysdrive:
                continue
            drives.append({"root": root, "label": label or letter, "fstype": fs or "unknown"})
    else:
        seen = set()
        for source, mp, fstype in linux_mounts():
            if not source.startswith("/dev/"):
                continue
            if not any(mp.startswith(r) for r in LINUX_DRIVE_MOUNT_ROOTS) or mp in seen:
                continue
            seen.add(mp)
            drives.append({"root": mp, "label": os.path.basename(mp) or mp, "fstype": fstype})
    return drives


def discover_targets(cfg=None):
    """All targets this computer can see now. Each is a dict with id, kind ('folder'
    or 'drive'), path, name, mounted, and the settings."""
    cfg = cfg or load_config()
    out = []
    for f in cfg["folders"]:
        t = dict(f)
        t["kind"] = "folder"
        t["name"] = os.path.basename(f["path"].rstrip("/\\")) or f["path"]
        t["mounted"] = os.path.isdir(f["path"])
        out.append(t)
    seen = set()
    for d in list_drives():
        m = read_marker(d["root"])
        if m is None:
            continue
        if not m.get("id"):   # hand-made marker: give it an id so status can follow it
            try:
                m["id"] = write_marker(d["root"], m)
            except OSError:
                m["id"] = "drive-" + re.sub(r"[^A-Za-z0-9]", "_", d["root"])
        if m["id"] in seen:
            continue
        seen.add(m["id"])
        t = dict(m)
        t["kind"] = "drive"
        t["path"] = d["root"]
        t["name"] = m.get("label") or d["label"]
        t["fstype"] = d["fstype"]
        t["mounted"] = True
        out.append(t)
    for tid, info in cfg["known_drives"].items():
        if tid in seen:
            continue
        out.append(dict(DEFAULT_SETTINGS, id=tid, kind="drive", path=info.get("last_path", ""),
                        name=info.get("label", "drive"), mounted=False))
    return out


# ---------------------------------------------------------------- safety check

def _name_matches(name, patterns):
    return any(fnmatch.fnmatchcase(name, p) or fnmatch.fnmatchcase(name.lower(), p.lower())
               for p in patterns)


def sync_marker_in(folder):
    """Name of a sync-client marker directly inside folder, or None."""
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    for n in names:
        if _name_matches(n, SYNC_MARKER_PATTERNS):
            return n
        if n.lower() == "desktop.ini" and _desktop_ini_is_cloud(os.path.join(folder, n)):
            return n
    return None


def _desktop_ini_is_cloud(path):
    try:
        with open(path, "rb") as f:
            data = f.read(8192)
    except OSError:
        return False
    for enc in ("utf-16", "utf-8", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        return False
    return bool(DESKTOP_INI_PROVIDERS.search(text))


def _sync_folder_name(path):
    """A cloud folder name among path and its parents, or None."""
    home = os.path.realpath(os.path.expanduser("~"))
    p = path
    while True:
        name = os.path.basename(p.rstrip("/\\"))
        if name:
            parent = os.path.dirname(p.rstrip("/\\"))
            general = [x for x in SYNC_FOLDER_PATTERNS if x not in SYNC_FOLDER_HOME_ONLY]
            if _name_matches(name, general):
                return p
            if (name in SYNC_FOLDER_HOME_ONLY and
                    os.path.normcase(parent) == os.path.normcase(home)):
                return p
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent


def check_target(path, drive=False, mounts_text=None):
    """Is path plain local storage that can hold hard links?

    Returns (True, "") or (False, reason). Anything that cannot be confirmed is
    refused. This only looks at the path and its parent folders; the tree itself is
    checked by snapshot() before each run.
    """
    if not path:
        return False, "No path given."
    if IS_WINDOWS and (path.startswith("\\\\") or path.startswith("//")):
        return False, "This is a network location (\\\\server\\share). Only local drives and folders can be used."
    real = os.path.realpath(path)
    if not os.path.isdir(real):
        return False, "The folder does not exist or is not mounted: %s" % path
    if IS_WINDOWS and (real.startswith("\\\\?\\UNC\\") or real.startswith("\\\\")):
        return False, "This folder links to a network location (%s)." % real

    # where the folder lives
    if IS_WINDOWS:
        root = os.path.splitdrive(real)[0] + "\\"
        try:
            dtype, fs, _label = windows_drive_info(root)
        except OSError:
            return False, "Could not tell what kind of drive %s is." % root
        if dtype == DRIVE_REMOTE:
            return False, "%s is a network drive. Only local drives and folders can be used." % root
        if dtype not in (DRIVE_FIXED, DRIVE_REMOVABLE):
            return False, "%s is not a plain local drive (drive type %d)." % (root, dtype)
        if fs.upper() in ("FAT", "FAT32", "EXFAT"):
            return False, "%s is formatted %s, which cannot hold hard links. %s" % (root, fs, NTFS_HELP)
        if fs.upper() not in WINDOWS_OK_FS:
            return False, ("%s uses the file system %r, which is not a plain local NTFS or ReFS "
                           "drive (cloud drives such as Google Drive show up like this)." % (root, fs or "unknown"))
        for sync_root in windows_sync_roots() + windows_onedrive_folders():
            sr = os.path.realpath(sync_root)
            if is_within(real, sr) or is_within(sr, real):
                return False, "This folder is synced to the cloud (%s). Only plain local folders can be used." % sync_root
    else:
        if re.match(r"^/run/user/\d+/(gvfs|doc)(/|$)", real) or "/.gvfs" in real:
            return False, "This is a GNOME network or portal mount. Only local drives and folders can be used."
        mount = linux_mount_for(real, linux_mounts(mounts_text))
        if mount is None:
            return False, "Could not tell which drive holds this folder."
        source, mp, fstype = mount
        if fstype in NO_HARDLINK_FSTYPES:
            return False, ("%s is formatted %s, which cannot hold hard links. %s" % (mp, fstype, NTFS_HELP))
        if fstype not in LINUX_OK_FSTYPES:
            return False, ("%s is a %s file system, not a plain local drive. Network shares, "
                           "cloud mounts and virtual file systems can't be used." % (mp, fstype))
        if not source.startswith("/dev/"):
            return False, ("%s is mounted from %r, not from a local disk. Network shares and "
                           "cloud mounts can't be used." % (mp, source))

    # cloud-client folders and markers, here and above
    named = _sync_folder_name(real)
    if named:
        return False, "This folder is inside what looks like a cloud-sync folder (%s). Only plain local folders can be used." % named
    p = real
    while True:
        found = sync_marker_in(p)
        if found:
            where = "This folder" if p == real else "A folder above it (%s)" % p
            return False, "%s is synced by a cloud or sync app (found %s). Only plain local folders can be used." % (where, found)
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    if not os.access(real, os.W_OK):
        return False, "You don't have permission to change files in %s." % path
    return True, ""


# ---------------------------------------------------------------- snapshot

class TreeRefused(Exception):
    """The tree holds something that makes deduping unsafe."""


def excluded_rel(target):
    """Excluded paths relative to the root: built-in names plus the user's list."""
    return list(target.get("exclude", []))


def _is_builtin_excluded(name):
    return _name_matches(name, BUILTIN_EXCLUDES)


def snapshot(root, exclude=(), keep_stats=False):
    """Walk the tree without following links. Returns a dict:

    sig           changes whenever a file is added, removed, resized or modified
    files         regular files
    bytes         their total apparent size
    unique_files  distinct files on disk (hard links counted once)
    unique_bytes  their total size: what the tree really uses
    stats         with keep_stats: {absolute path: (size, mtime_ns, dev, ino, nlink)}

    Raises TreeRefused for a sync-client marker, a cloud placeholder file, or a link
    to another folder (symlink or junction) inside the tree, and OSError if the root
    can't be read.
    """
    exclude = set(exclude)
    files = total = 0
    sig = 0
    inodes = {}
    stats = {}
    stack = [("", root)]
    first = True
    while stack:
        rel_dir, path = stack.pop()
        try:
            it = os.scandir(path)
        except OSError:
            if first:
                raise
            continue
        first = False
        with it:
            for e in it:
                rel = e.name if not rel_dir else rel_dir + "/" + e.name
                if rel in exclude or (not rel_dir and _is_builtin_excluded(e.name)):
                    continue
                if _name_matches(e.name, SYNC_MARKER_PATTERNS):
                    raise TreeRefused("A sync app's marker was found inside: %s. Only plain local folders can be used." % rel)
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                attrs = getattr(st, "st_file_attributes", 0)
                if attrs & CLOUD_ATTRIBUTES:
                    raise TreeRefused("A cloud placeholder file was found inside: %s. Only plain local folders can be used." % rel)
                if e.is_symlink() or (attrs & FILE_ATTRIBUTE_REPARSE_POINT) or _is_junction(e):
                    try:
                        is_dir_link = os.path.isdir(e.path)
                    except OSError:
                        is_dir_link = False
                    if is_dir_link:
                        raise TreeRefused("A link to another folder was found inside: %s. Remove it or add it "
                                          "to the excluded paths." % rel)
                    continue   # file symlinks are left alone by jdupes
                if e.is_dir(follow_symlinks=False):
                    stack.append((rel, e.path))
                    continue
                if not e.is_file(follow_symlinks=False):
                    continue
                if e.name.lower() == "desktop.ini" and _desktop_ini_is_cloud(e.path):
                    raise TreeRefused("A cloud folder setting (desktop.ini) was found inside: %s." % rel)
                files += 1
                total += st.st_size
                sig ^= zlib.crc32(("%s\0%d\0%d" % (rel, st.st_size, st.st_mtime_ns)).encode("utf-8", "surrogateescape"))
                key = (st.st_dev, st.st_ino) if st.st_ino else ("path", rel)
                inodes[key] = st.st_size
                if keep_stats:
                    p = os.path.abspath(e.path)
                    stats[os.path.normcase(p) if IS_WINDOWS else p] = (
                        st.st_size, st.st_mtime_ns, st.st_dev, st.st_ino, getattr(st, "st_nlink", 1))
    sig = (files, total, sig)
    out = {"sig": list(sig), "files": files, "bytes": total,
           "unique_files": len(inodes), "unique_bytes": sum(inodes.values())}
    if keep_stats:
        out["stats"] = stats
    return out


def _is_junction(entry):
    fn = getattr(entry, "is_junction", None)
    try:
        return bool(fn()) if fn else False
    except OSError:
        return False


# ---------------------------------------------------------------- jdupes

def find_jdupes():
    """Path of jdupes, or None. Looks on PATH and next to this script (Windows build)."""
    import shutil
    here = os.path.dirname(os.path.abspath(__file__))
    for candidate in (shutil.which("jdupes"), os.path.join(here, "jdupes.exe"),
                      os.path.join(os.path.dirname(here), "jdupes.exe")):
        if candidate and os.path.isfile(candidate):
            return candidate
    return None


def jdupes_inputs(root, exclude):
    """Folders to give jdupes so it sees root minus the excluded paths.

    Returns (flat, deep). jdupes looks only at the files directly in a *flat* folder,
    and at everything under a *deep* one (they go after its -R option). The root, and
    any folder that holds an excluded path, are flat; every other folder is deep. So
    excluded paths are never read at all."""
    exclude = set(exclude)
    flat, deep = [], []

    def cover(rel_dir, path):
        flat.append(path)
        try:
            entries = sorted(os.scandir(path), key=lambda e: e.name)
        except OSError:
            return
        for e in entries:
            rel = e.name if not rel_dir else rel_dir + "/" + e.name
            if rel in exclude or (not rel_dir and _is_builtin_excluded(e.name)):
                continue
            if e.is_symlink() or not e.is_dir(follow_symlinks=False):
                continue
            if any(x.startswith(rel + "/") for x in exclude):
                cover(rel, e.path)
            else:
                deep.append(e.path)
    cover("", root)
    return flat, deep


def jdupes_command(jdupes, flat, deep):
    """jdupes in list mode: -0 separates names with NUL and groups with two NULs, so
    any file name survives. -1 keeps matches on one file system (hard links can't
    cross). The links are made by link_duplicates(), not by jdupes."""
    cmd = [jdupes, "-q", "-1", "-0", "-o", "time"] + list(flat)
    if deep:
        cmd += ["-R"] + list(deep)
    return cmd


def parse_jdupes_null(data):
    """Groups of paths from jdupes -0 output (bytes)."""
    if IS_WINDOWS:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("mbcs", "replace")
    else:
        text = os.fsdecode(data)
    groups = []
    for chunk in text.replace("\r\n", "\n").split("\0\0"):
        names = [n for n in chunk.split("\0") if n]
        if len(names) >= 2:
            groups.append(names)
    return groups


def link_duplicates(groups, stats, min_size=0):
    """Replace duplicates with hard links to one copy in each group.

    stats maps each file the snapshot saw (and so may be touched) to its
    (size, mtime_ns, dev, ino, nlink) at that time. Files not in stats (excluded,
    links, the marker) are skipped, and so is any file whose size or modification
    time has changed since: it is being written to. The copy kept is the one with
    the most links already, then the oldest. Each link is made under a temporary
    name beside the copy and then moved over it, so the copy's name never goes
    missing. Returns (files_linked, errors)."""
    linked, errors = 0, []
    for group in groups:
        members = []
        for p in group:
            key = os.path.normcase(os.path.abspath(p)) if IS_WINDOWS else os.path.abspath(p)
            if key in stats:
                members.append((p, stats[key]))
        if len(members) < 2 or members[0][1][0] < max(1, min_size):
            continue
        members.sort(key=lambda m: (-m[1][4], m[1][1], m[0]))
        keep, kst = members[0]
        if not _unchanged(keep, kst):
            continue
        for path, st in members[1:]:
            if (st[2], st[3]) == (kst[2], kst[3]) or st[2] != kst[2] or st[0] != kst[0]:
                continue
            if not _unchanged(path, st):
                continue
            tmp = "%s.autodedupe-tmp-%s" % (path, uuid.uuid4().hex[:8])
            try:
                os.link(keep, tmp)
                os.replace(tmp, path)
                linked += 1
            except OSError as exc:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                errors.append("%s: %s" % (path, exc.strerror or exc))
    return linked, errors


def _unchanged(path, st):
    import stat as statmod
    try:
        now = os.lstat(path)
    except OSError:
        return False
    return (statmod.S_ISREG(now.st_mode) and now.st_size == st[0] and now.st_mtime_ns == st[1]
            and (now.st_dev, now.st_ino) == (st[2], st[3]))


class Lock:
    """A per-target lock file, so two runs never touch one target at once."""

    def __init__(self, target_id):
        self.path = os.path.join(locks_dir(), "%s.lock" % target_id)
        self.held = False

    def acquire(self):
        os.makedirs(locks_dir(), exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    with open(self.path) as f:
                        pid = int(f.read().strip() or "0")
                except (OSError, ValueError):
                    pid = 0
                if pid and pid_alive(pid):
                    return False
                try:
                    os.unlink(self.path)   # left behind by a process that died
                except OSError:
                    return False
                continue
            with os.fdopen(fd, "w") as f:
                f.write(str(os.getpid()))
            self.held = True
            return True
        return False

    def release(self):
        if self.held:
            try:
                os.unlink(self.path)
            except OSError:
                pass
            self.held = False

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()


def pid_alive(pid):
    if pid <= 0:
        return False
    if IS_WINDOWS:
        import ctypes
        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(handle, ctypes.byref(code))
        k32.CloseHandle(handle)
        return bool(ok) and code.value == 259          # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:   # a zombie has exited; it only waits for its parent to collect it
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0] not in ("Z", "X")
    except (OSError, IndexError):
        return True


def dedupe(target, on_state=None):
    """Check a target and replace its duplicates with hard links.

    Returns a result dict: ok, message, files_linked, bytes_saved, snapshot (after);
    refused or busy is set when the run did not happen for that reason.
    on_state(state) is called when the work starts.
    """
    on_state = on_state or (lambda s: None)
    root = target["path"]
    ok, reason = check_target(root, drive=target.get("kind") == "drive")
    if not ok:
        return {"ok": False, "refused": True, "message": reason}
    exclude = excluded_rel(target)
    jd = find_jdupes()
    if not jd:
        return {"ok": False, "message": "jdupes was not found. Install it and make sure it is on PATH."}
    lock = Lock(target["id"])
    if not lock.acquire():
        return {"ok": False, "busy": True, "message": "Another run is already working on this target."}
    try:
        try:
            before = snapshot(root, exclude, keep_stats=True)
        except TreeRefused as exc:
            return {"ok": False, "refused": True, "message": str(exc)}
        except OSError as exc:
            return {"ok": False, "message": "Could not read %s: %s" % (root, exc.strerror or exc)}
        stats = before.pop("stats")
        on_state("deduping")
        flat, deep = jdupes_inputs(root, exclude)
        cmd = jdupes_command(jd, flat, deep)
        log("run %s (%s): %d files" % (target.get("name"), root, before["files"]))
        try:
            proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, **SUBPROCESS_KW)
        except OSError as exc:
            return {"ok": False, "message": "Could not run jdupes: %s" % exc, "snapshot": before}
        err = proc.stderr.decode("utf-8", "replace").strip()
        if proc.returncode != 0:
            msg = "jdupes stopped with an error (exit code %d)%s" % (
                proc.returncode, ": " + err.splitlines()[-1] if err else "")
            log(msg)
            return {"ok": False, "message": msg, "snapshot": before}
        linked, errors = link_duplicates(parse_jdupes_null(proc.stdout), stats,
                                         target.get("min_size", 0))
        try:
            after = snapshot(root, exclude)
        except (TreeRefused, OSError):
            after = before
        saved = max(0, before["unique_bytes"] - after["unique_bytes"])
        result = {"ok": not errors, "message": "", "files_linked": linked, "bytes_saved": saved,
                  "snapshot": after}
        if errors:
            result["message"] = "%d file%s could not be linked, e.g. %s" % (
                len(errors), "" if len(errors) == 1 else "s", errors[0])
            for e in errors[:50]:
                log("link failed: " + e)
        log("done %s: %d files linked, %d bytes saved" % (target.get("name"), linked, saved))
        return result
    finally:
        lock.release()


# ---------------------------------------------------------------- status files

def status_path(target_id):
    return os.path.join(status_dir(), "%s.json" % re.sub(r"[^A-Za-z0-9_.-]", "_", target_id))


def read_status(target_id):
    return read_json(status_path(target_id), {}) or {}


def write_status(target_id, **fields):
    s = read_status(target_id)
    s.update(fields)
    s["updated"] = time.time()
    try:
        write_json(status_path(target_id), s)
    except OSError:
        pass
    return s


def remove_status(target_id):
    try:
        os.unlink(status_path(target_id))
    except OSError:
        pass


def record_result(target, result):
    """Write a finished run into the target's status file."""
    s = read_status(target["id"])
    fields = {"name": target.get("name"), "path": target.get("path"), "kind": target.get("kind"),
              "last_run": time.time()}
    if result.get("ok"):
        fields.update(state="watching", detail="", last_error="",
                      last_linked=result.get("files_linked", 0),
                      last_saved=result.get("bytes_saved", 0),
                      total_saved=s.get("total_saved", 0) + result.get("bytes_saved", 0))
    elif result.get("refused"):
        fields.update(state="refused", detail=result["message"], last_error=result["message"])
    elif result.get("busy"):
        fields = {"state": "deduping"}
    else:
        fields.update(state="error", detail=result["message"], last_error=result["message"],
                      total_saved=s.get("total_saved", 0) + result.get("bytes_saved", 0))
    return write_status(target["id"], **fields)


def watcher_info():
    """The watcher's heartbeat, with 'running' True if it beat recently."""
    info = read_json(watcher_status_path(), {}) or {}
    beat = info.get("heartbeat", 0)
    info["running"] = bool(beat and time.time() - beat < 20 and pid_alive(int(info.get("pid", 0))))
    return info


# ---------------------------------------------------------------- run requests

def request_run(target_id="all"):
    """Ask the watcher to run a target (or 'all') now, without waiting for quiet."""
    os.makedirs(requests_dir(), exist_ok=True)
    write_json(os.path.join(requests_dir(), "%s-%s.json" % (int(time.time() * 1000), new_id())),
               {"target": target_id})


def take_requests():
    """Read and delete pending run requests. Returns a set of target ids ('all' allowed)."""
    out = set()
    try:
        names = sorted(os.listdir(requests_dir()))
    except OSError:
        return out
    for n in names:
        if not n.endswith(".json") or n.startswith(".tmp-"):
            continue
        p = os.path.join(requests_dir(), n)
        data = read_json(p, {}) or {}
        try:
            os.unlink(p)
        except OSError:
            continue
        if isinstance(data.get("target"), str):
            out.add(data["target"])
    return out


# ---------------------------------------------------------------- overall state

PROBLEM_STATES = ("refused", "error")


def all_statuses(targets=None):
    """Status of every known target, keyed by id."""
    targets = targets if targets is not None else discover_targets()
    return {t["id"]: dict(read_status(t["id"]), name=t["name"], path=t["path"], kind=t["kind"],
                          mounted=t["mounted"]) for t in targets}


def overall_state(statuses, watcher, paused):
    """One word for the tray icon, plus a tooltip.

    'stopped' (no watcher running), 'problem' (a target refused or failed), 'busy'
    (deduping or waiting for writes to stop), 'paused', or 'idle'."""
    total = sum(s.get("total_saved", 0) or 0 for s in statuses.values())
    last = max([s.get("last_run", 0) or 0 for s in statuses.values()] + [0])
    tail = "Last run: %s. Space saved: %s." % (human_time(last), human_size(total))
    problems = [s for s in statuses.values() if s.get("state") in PROBLEM_STATES and s.get("mounted", True)]
    busy = [s for s in statuses.values() if s.get("state") in ("deduping", "waiting")]
    if problems:
        names = ", ".join(s.get("name") or "?" for s in problems)
        return "problem", "Auto-dedupe: needs attention (%s). %s" % (names, tail)
    if not watcher.get("running"):
        return "stopped", "Auto-dedupe: the watcher is not running. %s" % tail
    if busy:
        doing = [s for s in busy if s.get("state") == "deduping"]
        word = "deduping" if doing else "waiting for writes to stop"
        return "busy", "Auto-dedupe: %s (%s). %s" % (word, ", ".join(s.get("name") or "?" for s in busy), tail)
    if paused:
        return "paused", "Auto-dedupe: paused. %s" % tail
    return "idle", "Auto-dedupe: watching %d target%s. %s" % (
        len(statuses), "" if len(statuses) == 1 else "s", tail)


STATE_LABELS = {"new": "Not checked yet", "watching": "Watching", "waiting": "Waiting for writes to finish",
                "deduping": "Deduping…", "not mounted": "Not mounted", "refused": "Refused",
                "error": "Error", "paused": "Paused", "off": "Off"}


# ---------------------------------------------------------------- formatting

def human_size(n):
    n = float(n or 0)
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%d %s" % (n, unit)) if unit == "bytes" else ("%.1f %s" % (n, unit))
        n /= 1024.0


def human_time(ts):
    if not ts:
        return "never"
    delta = time.time() - ts
    if delta < 60:
        return "just now"
    if delta < 3600:
        return "%d min ago" % (delta // 60)
    if delta < 86400:
        return time.strftime("%H:%M", time.localtime(ts))
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def script_path(name):
    """Path of a sibling script (autodedupe-watcher, -manager, -tray)."""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), name)


def gui_python():
    """The Python to start a GUI or the watcher with: pythonw.exe on Windows (no console)."""
    exe = sys.executable
    if IS_WINDOWS:
        w = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.isfile(w):
            return w
    return exe


def spawn_detached(args):
    """Start a background process that outlives this one."""
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
              close_fds=True)
    if IS_WINDOWS:
        kw["creationflags"] = 0x00000008 | 0x00000200 | subprocess.CREATE_NO_WINDOW  # DETACHED, NEW_GROUP
    else:
        kw["start_new_session"] = True
    proc = subprocess.Popen(args, **kw)
    import threading   # collect it when it exits, so no zombie is left behind
    threading.Thread(target=proc.wait, daemon=True).start()
    return proc
