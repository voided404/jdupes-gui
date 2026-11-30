"""Tests for replace-with-links, savings, cancel, and the pseudo-console stream parsing."""
import importlib.machinery, importlib.util, errno, os, subprocess, sys, threading, time
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

PATH = sys.argv[1]
fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c: fails.append(m)

def load(p, name):
    loader = importlib.machinery.SourceFileLoader(name, p)
    spec = importlib.util.spec_from_loader(name, loader)
    m = importlib.util.module_from_spec(spec); loader.exec_module(m); return m

g = load(PATH, "jg")
W = "/tmp/linkunit"
os.system("rm -rf %s && mkdir -p %s" % (W, W))
def write(p, data):
    with open(p, "wb") as f: f.write(data)
    return p
def leftovers(d):
    return [n for n in os.listdir(d) if "jdupes-tmp" in n]

# --- link primitives
d = W + "/hard"; os.makedirs(d)
keep = write(d + "/keep.bin", b"x" * 1000)
dup = write(d + "/dup.bin", b"x" * 1000)
freed = g.replace_with_link(dup, keep, g.LINK_HARD)
check(freed == 1000 and os.stat(dup).st_ino == os.stat(keep).st_ino, "hard link replaces dup, frees its size")
check(open(dup, "rb").read() == b"x" * 1000 and leftovers(d) == [], "hard link content intact, no temp files left")
check(g.replace_with_link(dup, keep, g.LINK_HARD) == 0, "already-linked copy frees nothing and is left alone")

d = W + "/sym"; os.makedirs(d)
keep = write(d + "/keep.bin", b"y" * 500)
dup = write(d + "/dup.bin", b"y" * 500)
freed = g.replace_with_link(dup, keep, g.LINK_SYMBOLIC)
check(freed == 500 and os.path.islink(dup) and os.readlink(dup) == os.path.abspath(keep), "symbolic link replaces dup, frees its size")
check(open(dup, "rb").read() == b"y" * 500 and leftovers(d) == [], "symbolic link reads the same data, no temp files")

d = W + "/shared"; os.makedirs(d)
keep = write(d + "/keep.bin", b"z" * 700)
dup = write(d + "/dup.bin", b"z" * 700)
os.link(dup, d + "/elsewhere.bin")   # dup has another name, so replacing it frees nothing
freed = g.replace_with_link(dup, keep, g.LINK_HARD)
check(freed == 0 and os.stat(dup).st_ino == os.stat(keep).st_ino, "copy with another name frees 0 bytes")

# failure injection: the original must survive, and no temp link may remain
d = W + "/fail"; os.makedirs(d)
keep = write(d + "/keep.bin", b"q" * 300)
dup = write(d + "/dup.bin", b"q" * 300)
ino_before = os.stat(dup).st_ino
real_replace, real_link, real_symlink = os.replace, os.link, os.symlink
def bad_replace(a, b): raise PermissionError("file in use")
os.replace = bad_replace
try:
    try:
        g.replace_with_link(dup, keep, g.LINK_HARD); check(False, "replace failure should raise")
    except PermissionError:
        check(True, "replace failure raises")
finally:
    os.replace = real_replace
check(os.stat(dup).st_ino == ino_before and open(dup, "rb").read() == b"q" * 300 and leftovers(d) == [],
      "failed replace leaves the original file and no temp link")

def bad_link(a, b): raise OSError(errno.EXDEV, "cross-device link")
os.link = bad_link
try:
    try:
        g.replace_with_link(dup, keep, g.LINK_HARD); check(False, "cross-device failure should raise")
    except OSError:
        check(True, "cross-device hard link raises")
finally:
    os.link = real_link
check(os.stat(dup).st_ino == ino_before and leftovers(d) == [], "failed link leaves the original file and no temp link")

# delete: frees the size only when this was the last name
d = W + "/del"; os.makedirs(d)
a = write(d + "/one.bin", b"d" * 40)
check(g.delete_file(a) == 40 and not os.path.exists(a), "delete frees size of a single-name file")
b = write(d + "/two.bin", b"d" * 40); os.link(b, d + "/alias.bin")
check(g.delete_file(b) == 0 and os.path.exists(d + "/alias.bin"), "delete of a shared file frees nothing")
check(g.estimate_saving([d + "/alias.bin", d + "/missing.bin"]) == 40, "estimate counts the last name for data and skips missing files")

# --- pseudo-console stream: ANSI escapes split at any byte, progress still found
check(g._split_incomplete_escape("abc\x1b[3") == ("abc", "\x1b[3"), "escape cut off at chunk end is held back")
check(g._split_incomplete_escape("abc\x1b[31mX") == ("abc\x1b[31mX", ""), "complete escape is not held back")
check(g._split_incomplete_escape("abc\x1b") == ("abc", "\x1b"), "lone escape held back")
stream = ("\x1b[?25l\rScanning: 0 files, 1 dirs (in 1 specified)\x1b[K\r\n"
          "\x1b]0;jdupes\x07\x1b[1mProgress [0/10, 0 pairs matched] 0%\x1b[0m\r"
          "\x1b[2KProgress [5/10, 1 pairs matched] 50%\r\n"
          "could not stat dir /x\r\n\x1b[?25h").encode()
def stream_result(split_points):
    rfd, wfd = os.pipe()
    seen = []
    def writer():
        last = 0
        for p in split_points + [len(stream)]:
            os.write(wfd, stream[last:p]); last = p
            time.sleep(0.001)
        os.close(wfd)
    t = threading.Thread(target=writer); t.start()
    msgs = g._read_stderr(rfd, seen.append, strip_ansi=True)
    t.join(); os.close(rfd)
    return seen, msgs
seen, msgs = stream_result([])
check(("hashing", 5, 10, 1, 50) in seen, "progress found through escape sequences")
check(msgs == ["could not stat dir /x"], f"messages clean of escapes: {msgs}")
import random
random.seed(3)
ok = True
for _ in range(60):
    pts = sorted(random.sample(range(1, len(stream)), 12))
    s2, m2 = stream_result(pts)
    if m2 != msgs or ("hashing", 5, 10, 1, 50) not in s2:
        ok = False; break
check(ok, "60 random byte-split streams give the same progress and messages")

# --- command line for cmd.exe (Windows); string logic only
line = g.cmd_line_for_jdupes(["jdupes", "-S", "--order=name", "C:\\data\\my files", "--recurse:", "D:\\x"], "C:\\Temp\\out.txt")
check('/d /s /c "' in line and '"C:\\my files"' not in line and '1>"C:\\Temp\\out.txt"' in line and '"C:\\data\\my files"' in line,
      "cmd.exe line quotes paths with spaces and redirects stdout only: " + line[-80:])

# --- GUI: replace with links, savings, cancel
Gtk_MD = g.Gtk.MessageDialog
def wait_until(cond, timeout=60):
    end = time.monotonic() + timeout
    while not cond() and time.monotonic() < end:
        while Gtk.events_pending(): Gtk.main_iteration_do(False)
        time.sleep(0.005)
    for _ in range(5):
        while Gtk.events_pending(): Gtk.main_iteration_do(False)

def make_window(folders):
    win = g.GfdupesWindow("t")
    stack = win.get_child().get_children()[1]
    stack.set_visible_child_name("second")
    sec = stack.get_child_by_name("second")
    for f in folders: sec.first_box.list_store.append([True, f])
    sec.update_run_button_enable()
    for _ in range(20):
        while Gtk.events_pending(): Gtk.main_iteration_do(False)
        time.sleep(0.01)
    summaries = []
    sec._show_error = lambda text, secondary="", details="", warning=False: summaries.append(("error", text, details))
    return win, sec, summaries

def build_fixture(root):
    os.system("rm -rf %s && mkdir -p %s/a %s/b" % (root, root, root))
    for i in range(3):
        data = bytes([65 + i]) * (1000 * (i + 1))
        write("%s/a/k%d.bin" % (root, i), data)
        write("%s/b/d%d.bin" % (root, i), data)
    data = b"Z" * 4000  # a group where every copy will be ticked
    write("%s/a/z1.bin" % root, data); write("%s/b/z2.bin" % root, data)

def run_search_and_wait(sec):
    sec.run_button_clicked(None)
    wait_until(lambda: not sec._running, 60)

def ticks(sec):
    model = sec.third_box.file_store
    return [(row[1], [(c[1], c[0]) for c in row.iterchildren()]) for row in model]

def set_tick(sec, path, value):
    model = sec.third_box.file_store
    for row in model:
        for child in row.iterchildren():
            if child[1] == path:
                child[0] = value
                return
    raise KeyError(path)

def op_wait(sec):
    wait_until(lambda: not sec.third_box.operation_running, 60)

# 1. hard links (default), with a group where every copy is ticked (must be skipped)
root = W + "/gui_hard"; build_fixture(root)
win, sec, errors = make_window([root + "/a", root + "/b"])
run_search_and_wait(sec)
t = sec.third_box
check(sec.third_box.link_kind_combo.get_active() == 0 and t.link_kind() == g.LINK_HARD, "hard links is the default link kind")
groups = ticks(sec)
check(len(groups) == 4, f"four duplicate groups found ({len(groups)})")
for header, kids in groups:
    if any("z1.bin" in p for p, _ in kids):
        for p, _ in kids:
            set_tick(sec, p, True)
groups = ticks(sec)
expected = {}
for header, kids in groups:
    unticked = [p for p, tk in kids if not tk]
    ticked = [p for p, tk in kids if tk]
    if unticked and ticked:
        expected[unticked[0]] = ticked
zgroup = [header for header, kids in groups if any("z1" in p or "z2" in p for p, _ in kids)][0]
for header, kids in groups:
    if any("z1.bin" in p for p, _ in kids):
        for p, _ in kids:
            set_tick(sec, p, True)
freed_expected = sum(os.stat(p).st_size for ds in expected.values() for p in ds)
Gtk_MD.run = lambda self: Gtk.ResponseType.OK
real_show = g.show_message_dialog
summaries = []
g.show_message_dialog = lambda parent, text, secondary="", details="", warning=False, info=False: summaries.append((text, secondary, warning))
try:
    t.link_btt.clicked()
    op_wait(sec)
finally:
    g.show_message_dialog = real_show
    del Gtk_MD.run
check(not sec.third_box.operation_running, "link operation finished")
ok = True
for keep, dups in expected.items():
    for dup in dups:
        ok = ok and os.path.exists(dup) and os.stat(dup).st_ino == os.stat(keep).st_ino
check(ok and len(expected) == 3, "each ticked copy is now a hard link to its kept copy (3 groups)")
check(all(open(p, "rb").read() == open(k, "rb").read() for k, ds in expected.items() for p in ds), "linked files have the same content")
check(all(os.path.exists(z) for z in [root + "/a/z1.bin", root + "/b/z2.bin"]) and len(t.file_store) == 1,
      "fully ticked group is left alone and stays in the list")
check(t.saved_bytes == freed_expected, f"saved bytes match the replaced copies ({t.saved_bytes} vs {freed_expected})")
check(summaries and summaries[0][0] == "Replaced 3 files with hard links"
      and "Space saved:" in summaries[0][1] and "left alone" in summaries[0][1] and summaries[0][2] is True,
      f"summary reports the replacement and the skipped group: {summaries[:1]}")
check("Space saved:" in t.savings_label.get_text() and t.savings_label.get_text().endswith(g.num_bytes_to_human_string(freed_expected).strip()),
      "savings label shows the space saved: " + t.savings_label.get_text())
check(not any("jdupes-tmp" in n for n in os.listdir(root + "/b")) and not any("jdupes-tmp" in n for n in os.listdir(root + "/a")),
      "no temporary files left behind")
for _h, _kids in ticks(sec):
    for _p, _ in _kids: set_tick(sec, _p, False)
t.update_delete_button_enable()
check(t.link_btt.get_sensitive() is False, "link button disabled again when nothing is ticked")
win.destroy()

# 2. symbolic links from the combo box
root = W + "/gui_sym"; build_fixture(root)
win, sec, errors = make_window([root + "/a", root + "/b"])
run_search_and_wait(sec)
t = sec.third_box
t.link_kind_combo.set_active(1)
check(t.link_kind() == g.LINK_SYMBOLIC, "symbolic links can be chosen")
for header, kids in ticks(sec):
    if any("z1.bin" in p for p, _ in kids):
        for p, _ in kids: set_tick(sec, p, True)
sec.third_box.update_delete_button_enable()
summaries = []
Gtk_MD.run = lambda self: Gtk.ResponseType.OK
g.show_message_dialog = lambda parent, text, secondary="", details="", warning=False, info=False: summaries.append((text, secondary, warning))
try:
    t.link_btt.clicked()
    op_wait(sec)
finally:
    g.show_message_dialog = real_show
    del Gtk_MD.run
links = [os.path.join(dp, f) for dp, _, fs in os.walk(root) for f in fs if os.path.islink(os.path.join(dp, f))]
check(len(links) == 3 and all(os.path.exists(l) for l in links), f"three symbolic links created and working ({len(links)})")
check(summaries and summaries[0][0] == "Replaced 3 files with symbolic links", f"summary names symbolic links: {summaries[:1]}")
win.destroy()

# 3. cancel a file operation: processed files are complete, the rest are untouched
root = W + "/gui_cancel"; os.system("rm -rf %s && mkdir -p %s/a %s/b" % (root, root, root))
for i in range(60):
    data = ("%04d" % i).encode() * 50
    write("%s/a/f%02d.bin" % (root, i), data); write("%s/b/g%02d.bin" % (root, i), data)
win, sec, errors = make_window([root + "/a", root + "/b"])
run_search_and_wait(sec)
t = sec.third_box
check(len(t.file_store) == 60, f"60 groups for the cancel test ({len(t.file_store)})")
real_apply = g.apply_file_action
def slow_apply(action, path, keep, link_kind):
    time.sleep(0.01)
    return real_apply(action, path, keep, link_kind)
g.apply_file_action = slow_apply
summaries = []
Gtk_MD.run = lambda self: Gtk.ResponseType.OK
g.show_message_dialog = lambda parent, text, secondary="", details="", warning=False, info=False: summaries.append((text, secondary, warning))
try:
    t.link_btt.clicked()
    wait_until(lambda: t._op is not None and t._op["total"] > 0 and t.op_bar.get_text().startswith("Working") , 10)
    time.sleep(0.15)
    t.op_cancel_btt.clicked()
    op_wait(sec)
finally:
    g.apply_file_action = real_apply
    g.show_message_dialog = real_show
    del Gtk_MD.run
linked = 0; untouched = 0
for i in range(60):
    dup = "%s/b/g%02d.bin" % (root, i); keep = "%s/a/f%02d.bin" % (root, i)
    if os.path.exists(dup) and os.stat(dup).st_ino == os.stat(keep).st_ino: linked += 1
    elif os.path.exists(dup) and open(dup, "rb").read() == open(keep, "rb").read() and not os.path.islink(dup): untouched += 1
check(0 < linked < 60 and linked + untouched == 60, f"cancelled run: {linked} linked, {untouched} untouched, none half-done")
check(summaries and "Cancelled after" in summaries[0][1] and summaries[0][2] is True, f"cancel is reported: {summaries[:1]}")
check(not any("jdupes-tmp" in n for n in os.listdir(root + "/b")), "cancel leaves no temporary files")
win.destroy()

# 4. cancelling a search changes nothing and shows the message
root = W + "/gui_searchcancel"; os.system("rm -rf %s && mkdir -p %s && cp -r /tmp/jdtest3/a %s/a && cp -r /tmp/jdtest3/b %s/b" % (root, root, root, root))
before = {p: os.stat(p).st_ino for dp, _, fs in os.walk(root) for p in [os.path.join(dp, f) for f in fs]}
win, sec, errors = make_window([root + "/a", root + "/b"])
sec.run_button_clicked(None)
wait_until(lambda: sec._proc is not None, 10)
time.sleep(0.2)
sec.cancel_search_btt.clicked()
wait_until(lambda: not sec._running, 30)
check(not sec._running, "search returns control after cancel")
check(len(sec.third_box.file_store) == 0, "cancelled search shows no results")
check("Search cancelled" in sec.third_box.fileinfotext.get_label(), "cancelled search is labelled: " + sec.third_box.fileinfotext.get_label())
still = subprocess.run(["pgrep", "-x", "jdupes"], capture_output=True).stdout.strip()
check(not still, "no jdupes process left after cancel")
after = {p: os.stat(p).st_ino for dp, _, fs in os.walk(root) for p in [os.path.join(dp, f) for f in fs]}
check(before == after, "search cancel changed no files")
win.destroy()

print("\nFAILURES:", fails or "none")
sys.exit(1 if fails else 0)
