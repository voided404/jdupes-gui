import importlib.machinery, importlib.util, json, os, subprocess, sys, time
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

mod_path, mode, out_json, shot, *folders = sys.argv[1:]
loader = importlib.machinery.SourceFileLoader("jdupes_gui", mod_path)
spec = importlib.util.spec_from_loader("jdupes_gui", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)

win = mod.GfdupesWindow("jdupes-gui")
stack = win.get_child().get_children()[1]
sec = stack.get_child_by_name("second")
stack.set_visible_child_name("second")
for f in folders:
    sec.first_box.list_store.append([True, f])
sec.update_run_button_enable()

beats, progress_texts, run_btn_states = [], [], []
shot_taken = [False]
def beat():
    now = time.monotonic()
    beats.append(now)
    if mode == "new":
        txt = sec.progress_bar.get_text()
        if txt and (not progress_texts or progress_texts[-1] != txt):
            progress_texts.append(txt)
        if sec._running:
            run_btn_states.append(sec.run_btt.get_sensitive())
        if (not shot_taken[0] and sec._running and txt and "Hashing" in txt
                and sec.progress_bar.get_fraction() > 0.3):
            shot_taken[0] = True
            subprocess.run(["import", "-window", "root", shot], check=False)
    return True
GLib.timeout_add(20, beat)

def pump(seconds=0.0):
    end = time.monotonic() + seconds
    while True:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        if time.monotonic() >= end:
            break
        time.sleep(0.002)

pump(0.3)  # let the window map and the heartbeat start

copy_during = None
t0 = time.monotonic()
sec.run_btt.clicked()          # real button signal, same as a user click
if mode == "new":
    run_btn_during = sec.run_btt.get_sensitive()
    copy_during = sec.cp_cmd_btt.get_sensitive()
    progress_visible = sec.progress_box.get_visible()
    # a second click while running must be ignored
    sec.run_btt.clicked()
    deadline = time.monotonic() + 120
    while sec._running and time.monotonic() < deadline:
        pump(0.005)
    pump(0.2)
    run_btn_after = sec.run_btt.get_sensitive()
    progress_hidden = not sec.progress_box.get_visible()
else:
    run_btn_during = progress_visible = progress_hidden = run_btn_after = None
    pump(0.3)
elapsed = time.monotonic() - t0

store = sec.third_box.file_store
tree = []
for parent in store:
    kids = [[row[0], row[1]] for row in parent.iterchildren()]
    tree.append({"header": parent[1], "kids": kids})

gaps = [b - a for a, b in zip(beats, beats[1:])]
result = {
    "mode": mode,
    "elapsed": elapsed,
    "max_gap": max(gaps) if gaps else None,
    "gap_over_200ms": sum(1 for g in gaps if g > 0.2),
    "tree": tree,
    "stats_label": sec.third_box.fileinfotext.get_label(),
    "progress_texts": progress_texts[:50],
    "progress_texts_count": len(progress_texts),
    "run_btn_during": run_btn_during,
    "run_btn_states_during_run": sorted(set(run_btn_states)) if mode == "new" else None,
    "copy_btn_during": copy_during,
    "progress_visible_during": progress_visible,
    "progress_hidden_after": progress_hidden,
    "run_btn_after": run_btn_after,
    "shot": shot if shot_taken[0] else None,
}
json.dump(result, open(out_json, "w"), indent=1)
print(json.dumps({k: v for k, v in result.items() if k not in ("tree",)}, indent=1)[:1500])
win.destroy()
