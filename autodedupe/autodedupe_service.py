"""Install, start and stop the auto-dedupe watcher and the tray icon at login.

Linux: the watcher is a systemd *user* service (autodedupe-watcher.service), so it
keeps running without a desktop and restarts if it fails. Without systemd it is
started from an XDG autostart entry instead. The tray icon always uses an XDG
autostart entry (~/.config/autostart/autodedupe-tray.desktop), since it needs the
desktop session.

Windows: both are started at login from the per-user Run key
(HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run), which needs no
administrator rights. Stopping the watcher ends the process named in its heartbeat.
"""
import os
import shutil
import signal
import subprocess

import autodedupe_core as core

UNIT_NAME = "autodedupe-watcher.service"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
WATCHER, TRAY, MANAGER = "autodedupe-watcher", "autodedupe-tray", "autodedupe-manager"


def launch_command(name):
    """The command that starts one of the auto-dedupe programs.

    In the packaged Windows build the scripts sit next to jdupes-gui.pyw, the launcher
    that sets up the bundled GTK runtime; it is given the program's name."""
    here = os.path.dirname(os.path.abspath(__file__))
    launcher = os.path.join(here, "jdupes-gui.pyw")
    if core.IS_WINDOWS and os.path.isfile(launcher):
        return [core.gui_python(), launcher, name]
    return [core.gui_python(), core.script_path(name)]


def _quote_systemd(arg):
    return '"%s"' % arg.replace("\\", "\\\\").replace('"', '\\"')


def _quote_desktop(arg):
    return '"%s"' % arg.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$")


def _quote_windows(args):
    return subprocess.list2cmdline(args)


# ---------------------------------------------------------------- Linux

def user_config_home():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")


def unit_path():
    return os.path.join(user_config_home(), "systemd", "user", UNIT_NAME)


def autostart_path(name):
    return os.path.join(user_config_home(), "autostart", "%s.desktop" % name)


def _systemctl(*args):
    try:
        return subprocess.run(["systemctl", "--user"] + list(args), stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None


def has_systemd():
    if not shutil.which("systemctl"):
        return False
    r = _systemctl("show-environment")
    return r is not None and r.returncode == 0


def unit_text():
    cmd = " ".join(_quote_systemd(a) for a in launch_command(WATCHER))
    return ("[Unit]\n"
            "Description=Auto-dedupe watcher (hard-links duplicate files once writes stop)\n\n"
            "[Service]\n"
            "ExecStart=%s\n"
            "Restart=on-failure\n"
            "RestartSec=10\n"
            "Nice=10\n"
            "IOSchedulingClass=idle\n\n"
            "[Install]\n"
            "WantedBy=default.target\n" % cmd)


def desktop_text(name, title, comment):
    cmd = " ".join(_quote_desktop(a) for a in launch_command(name))
    return ("[Desktop Entry]\nType=Application\nName=%s\nComment=%s\nExec=%s\n"
            "Icon=drive-harddisk\nTerminal=false\nX-GNOME-Autostart-enabled=true\n"
            "NoDisplay=true\n" % (title, comment, cmd))


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _remove(path):
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


# ---------------------------------------------------------------- Windows

def _run_key_get(name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _run_key_set(name, value):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if value is None:
            try:
                winreg.DeleteValue(k, name)
            except OSError:
                pass
        else:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)


# ---------------------------------------------------------------- watcher

def watcher_installed():
    if core.IS_WINDOWS:
        return _run_key_get(WATCHER) is not None
    return os.path.isfile(unit_path()) or os.path.isfile(autostart_path(WATCHER))


def install_watcher():
    """Start the watcher at every login, and now. Returns an error message or None."""
    if core.IS_WINDOWS:
        _run_key_set(WATCHER, _quote_windows(launch_command(WATCHER)))
        return start_watcher()
    if has_systemd():
        _write(unit_path(), unit_text())
        _remove(autostart_path(WATCHER))
        _systemctl("daemon-reload")
        r = _systemctl("enable", "--now", UNIT_NAME)
        if r is None or r.returncode != 0:
            return "systemctl could not enable the service: %s" % ((r.stderr or "").strip() if r else "not available")
        return None
    _write(autostart_path(WATCHER), desktop_text(WATCHER, "Auto-dedupe watcher",
                                                 "Hard-links duplicate files once writes stop"))
    return start_watcher()


def uninstall_watcher():
    stop_watcher()
    if core.IS_WINDOWS:
        _run_key_set(WATCHER, None)
        return None
    if os.path.isfile(unit_path()):
        _systemctl("disable", "--now", UNIT_NAME)
        _remove(unit_path())
        _systemctl("daemon-reload")
    _remove(autostart_path(WATCHER))
    return None


def start_watcher():
    if core.watcher_info()["running"]:
        return None
    if not core.IS_WINDOWS and os.path.isfile(unit_path()) and has_systemd():
        r = _systemctl("start", UNIT_NAME)
        if r is None or r.returncode != 0:
            return "systemctl could not start the service: %s" % ((r.stderr or "").strip() if r else "not available")
        return None
    try:
        core.spawn_detached(launch_command(WATCHER))
    except OSError as exc:
        return "Could not start the watcher: %s" % exc
    return None


def stop_watcher():
    if not core.IS_WINDOWS and os.path.isfile(unit_path()) and has_systemd():
        _systemctl("stop", UNIT_NAME)
    info = core.watcher_info()
    pid = int(info.get("pid", 0) or 0)
    if info["running"] and pid and pid != os.getpid():
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    return None


# ---------------------------------------------------------------- tray

def tray_autostart_installed():
    if core.IS_WINDOWS:
        return _run_key_get(TRAY) is not None
    return os.path.isfile(autostart_path(TRAY))


def set_tray_autostart(on):
    if core.IS_WINDOWS:
        _run_key_set(TRAY, _quote_windows(launch_command(TRAY)) if on else None)
    elif on:
        _write(autostart_path(TRAY), desktop_text(TRAY, "Auto-dedupe tray icon",
                                                  "Shows auto-dedupe status and opens the manager"))
    else:
        _remove(autostart_path(TRAY))


def start_tray():
    core.spawn_detached(launch_command(TRAY))
