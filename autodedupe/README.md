# Auto-dedupe

Auto-dedupe keeps a USB stick, or any folder, free of duplicate files. When files
stop being written, every duplicate is replaced by a hard link to one copy. The
copies keep their names and places, but the data is stored only once.

It is separate from the jdupes-gui window and has three parts:

| Program | What it does |
| --- | --- |
| `autodedupe-manager` | The window. Add folders, set up drives, change settings, run a target now, and install the background parts. |
| `autodedupe-tray` | A tray icon that shows the state (idle, busy, paused, needs attention). Its menu has **Open manager**, **Dedupe all now**, **Pause watching** and **Quit**. |
| `autodedupe-watcher` | Runs in the background with no window and does the actual work. |

## Hard links: what to know first

- Hard-linked copies are **one file under several names**. If you edit one copy, every copy changes.
  Deleting one copy leaves the others in place. Only use auto-dedupe where copies are meant to
  stay identical, such as photos, downloads or backups.
- After linking, every copy shows the permissions and modification time of the copy that was kept.
  The kept copy is the one that already has the most links, or else the oldest.
- A file is only linked if neither copy has changed since the scan, and jdupes has compared the
  full contents of both.

## Drives and folders

- **Folder:** use **Add folder…**. The folder is remembered on this computer only.
- **Drive:** use **Set up drive…**. This writes a small `.autodedupe` file at the root of the
  drive, holding the drive's settings. The settings travel with the drive, so every computer
  with auto-dedupe dedupes it, whatever drive letter or mount point it gets. Delete
  `.autodedupe` (or use **Remove**) to turn it off.

### Formatting a USB stick

FAT32 and exFAT, the usual formats for sticks, **cannot hold hard links**, and the manager
refuses them. For a stick used on both Linux and Windows, format it as **NTFS**. Formatting
erases the stick, so back it up first.

- **Windows:** in File Explorer, right-click the stick, choose **Format…**, then
  **File system: NTFS**.
- **Linux:** find the stick's device name with `lsblk`, then unmount it and run
  `sudo mkfs.ntfs -f -L STICK /dev/sdX1`. The `ntfs3` and `ntfs-3g` drivers both support hard links.

A stick used only on Linux can be ext4 or btrfs instead. Always eject the stick before
unplugging it.

## Plain local folders only

Network shares and cloud-sync folders are refused. A sync app could upload the linked copies
again, or undo the links. The check runs when a target is added and **again before every run**,
because a folder can start syncing later. If the check can't confirm that a location is plain
local storage, the target is refused. Its status shows **Refused** with the reason, and nothing
in it is changed.

Refused:

- **Network locations:** SMB/CIFS and NFS shares, `\\server\share` paths, mapped network drives,
  sshfs, rclone, GNOME (gvfs) mounts, and other FUSE file systems.
- **Linux file systems:** only ext2/3/4, btrfs, xfs, f2fs, NTFS (ntfs3 and ntfs-3g) and a few
  other disk file systems are allowed, and only when mounted from a local `/dev/…` device.
- **Windows drives:** only fixed or removable NTFS or ReFS drives are allowed. Google Drive's
  virtual drive is refused.
- **Cloud-sync folders:** any folder inside a Windows cloud sync root (OneDrive, Dropbox, Box,
  iCloud, Google Drive in mirror mode) or inside `%OneDrive%`.
- **Sync-app markers:** any folder where a sync app's marker is found in the folder, above it,
  or anywhere inside it. That covers Dropbox, Syncthing, Nextcloud/ownCloud, MEGA, pCloud,
  Insync, Resilio, and a `desktop.ini` that points at a cloud provider.
- **Cloud folder names:** folders inside one named like a cloud folder (`OneDrive*`,
  `Google Drive`, `My Drive`, `Dropbox`, `Nextcloud`, `iCloud Drive`, …).
- **Links and placeholders:** a link to another folder (symlink or junction) inside the target
  (exclude it, or remove it), and cloud placeholder files.

## When a run happens

The watcher checks each target every few seconds. It keeps each scan to about 10% of the time,
so big targets are checked less often. After a change, it waits until nothing has changed for
the target's **wait after the last write** (30 seconds by default), then runs. A target it sees
for the first time is deduped once, after that same wait. **Run now** in the manager and
**Dedupe all now** in the tray skip the wait.

Settings for each target:

- **Wait after the last write:** how long writes must have stopped before a run.
- **Skip files smaller than:** a minimum file size for linking.
- **Leave these alone:** paths relative to the target, one per line. They are never read or
  linked.

`System Volume Information`, `$RECYCLE.BIN`, `.Trash-*`, `lost+found` and the marker file are
always left alone.

## Installing

Needs Python 3, PyGObject with GTK 3, and `jdupes` on `PATH`, the same as jdupes-gui. On
Linux the tray icon uses AppIndicator when it is available (for example the
`gir1.2-ayatanaappindicator3-0.1` package; on GNOME also the AppIndicator extension).
Without it, a plain status icon is used.

Run `./autodedupe-manager`. Then, under **Background**:

- **Install** starts the watcher now and at every login.
  - **Linux:** a systemd user service, `~/.config/systemd/user/autodedupe-watcher.service`. It
    runs at low priority and restarts if it fails. Without systemd, an autostart entry is used.
  - **Windows:** a value in `HKCU\…\CurrentVersion\Run`. No administrator rights are needed.
- **Show the tray icon at login** adds the tray icon to the login autostart and starts it now.
- **Paused** stops all deduping without stopping the watcher.

The Windows installer of jdupes-gui adds an **Auto-dedupe manager** shortcut to the Start menu.

The watcher can also be run by hand:

    autodedupe-watcher                 # watch until stopped
    autodedupe-watcher --once PATH     # dedupe one registered target now
    autodedupe-watcher --run-all       # dedupe every target now

## Files

| | Linux | Windows |
| --- | --- | --- |
| Config (folders, paused) | `~/.config/autodedupe/config.json` | `%APPDATA%\autodedupe\config.json` |
| Status, log, locks | `~/.local/state/autodedupe/` | `%LOCALAPPDATA%\autodedupe\` |
| Drive settings | `.autodedupe` at the drive's root | same |

## Tests

    python3 tests/test_autodedupe_core.py autodedupe/
    xvfb-run -a python3 tests/test_autodedupe_gui.py autodedupe/
