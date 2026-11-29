import importlib.machinery, importlib.util, random, subprocess, sys, time

SRC = sys.argv[1]
loader = importlib.machinery.SourceFileLoader("jdupes_gui", SRC)
spec = importlib.util.spec_from_loader("jdupes_gui", loader)
g = importlib.util.module_from_spec(spec)
loader.exec_module(g)

failures = []
def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)

# 1. progress segment parsing
check(g.parse_jdupes_progress("Progress [174/212, 3 pairs matched] 82%") == ("hashing", 174, 212, 3, 82), "parse hashing line")
check(g.parse_jdupes_progress("Progress [0/1, 1 pair matched] 0%") == ("hashing", 0, 1, 1, 0), "parse singular pair")
check(g.parse_jdupes_progress("Scanning: 212 files, 2 items (in 3 specified)")[0] == "scanning", "parse scanning line")
check(g.parse_jdupes_progress("Scanning: 0 files, 1 dirs (in 1 specified)")[0] == "scanning", "parse scanning dirs line")
check(g.parse_jdupes_progress("/home/x/Progress [1/2, 0 pairs matched] 5%") is None, "filename containing progress text is not progress")
check(g.parse_jdupes_progress("123 bytes each:") is None, "group header is not progress")

# 2. parser gives identical messages/final progress regardless of chunking
stream = ("\rScanning: 0 files, 1 dirs (in 1 specified)\rScanning: 20 files, 2 items (in 3 specified)\n"
          "\rProgress [0/20, 0 pairs matched] 0%\rProgress [10/20, 1 pairs matched] 50%\r                \r"
          "could not stat dir /x/y\n"
          "\rProgress [20/20, 2 pairs matched] 100%\r   \r\n").encode()
def run_parser(chunks):
    seen = []
    p = g.JdupesStderrParser(seen.append)
    dec = __import__("codecs").getincrementaldecoder("utf-8")(errors="replace")
    for c in chunks:
        p.feed(dec.decode(c))
    p.feed(dec.decode(b"", final=True), final=True)
    return seen, p.messages
ref = run_parser([stream])
for trial in range(200):
    cuts = sorted(random.sample(range(1, len(stream)), random.randint(0, 25)))
    parts, prev = [], 0
    for c in cuts + [len(stream)]:
        parts.append(stream[prev:c]); prev = c
    got = run_parser(parts)
    if got[1] != ref[1] or got[0][-1] != ref[0][-1]:
        check(False, f"chunked parse differs (trial {trial})"); break
else:
    check(True, "200 random chunkings give identical messages and final progress")
check(ref[1] == ["Scanning: 0 files, 1 dirs (in 1 specified)"] or ref[1] == ["could not stat dir /x/y"], f"messages extracted: {ref[1]}")
check(ref[1] == ["could not stat dir /x/y"], "only the real error text is a message (no progress noise)")
check(ref[0][-1] == ("hashing", 20, 20, 2, 100), "final hashing progress is 100% (not dropped)")

# 3. run_jdupes vs original synchronous invocation, on a real tree with progress
tree_a, tree_b = "/tmp/jdtest3/a", "/tmp/jdtest3/b"
orig_cmd = ["jdupes", "-q", "-S", "--order=name", tree_a, tree_b]
new_cmd = ["jdupes", "-S", "--order=name", tree_a, tree_b]
ref_out = subprocess.run(orig_cmd, capture_output=True)
updates = []
t0 = time.monotonic()
out, rc, msgs = g.run_jdupes(new_cmd, progress_cb=updates.append)
elapsed = time.monotonic() - t0
check(rc == 0, "run_jdupes returncode 0")
check(out.encode() == ref_out.stdout, "stdout byte-identical to original '-q' invocation")
check(msgs == [], "no stray messages on clean run")
check(any(u[0] == "scanning" for u in updates), f"received scanning progress ({sum(u[0]=='scanning' for u in updates)} updates)")
hashing = [u for u in updates if u[0] == "hashing"]
check(len(hashing) >= 1, f"received hashing progress ({len(hashing)} updates)")
print("   progress samples:", updates[:2], "...", updates[-1:], "elapsed %.2fs" % elapsed)
groups_new = g.parse_jdupes_groups(out)
groups_old = g.parse_jdupes_groups(ref_out.stdout.decode())
check(groups_new == groups_old and len(groups_new) == 6, f"parsed groups equal original ({len(groups_new)} groups)")

# 4. error path: nonexistent dir -> non-zero rc and message
out, rc, msgs = g.run_jdupes(["jdupes", "-S", "/nonexistent_dir_for_test", tree_a, tree_b])
check(rc != 0 and any("could not stat" in m for m in msgs), f"error reported: rc={rc} msgs={msgs}")
check("bytes each" in out, "other folders still processed on error")

# 5. missing binary raises (worker turns this into a dialog), and fds are not leaked
import os
before = len(os.listdir("/proc/self/fd"))
try:
    g.run_jdupes(["jdupes-does-not-exist"])
    check(False, "missing binary should raise")
except FileNotFoundError:
    check(True, "missing binary raises FileNotFoundError")
check(len(os.listdir("/proc/self/fd")) == before, "no file descriptors leaked after failure/success")
for _ in range(20):
    g.run_jdupes(["jdupes", "-S", tree_a, tree_b])
check(len(os.listdir("/proc/self/fd")) == before, "no fd leak after 20 runs")

print("\nFAILURES:", failures if failures else "none")
sys.exit(1 if failures else 0)
