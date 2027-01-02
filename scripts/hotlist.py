"""Hot lifted functions from an all-thread sample (HOS_SAMPLE_ALL, scripts/crit.py): for each sample of a game thread
running in timeLink.exe (on Linux timeLink), the innermost lifted function (f_...) is charged. Writes the functions that make up the
first <share> of those samples, hottest first, one a line, for the lift's A64_HOT_FUNCS (their FP ops call the
helpers' inline fast paths; with A64_HOT_CHUNK=1 they are compiled together in code_hot.c).

    python -I scripts/hotlist.py work/runs/<run>_all.txt <out> [share 0.85] [max 1500]

The choice itself is nx2/hot_list.py's, which a player's recording goes through too (host/hot_record.c).
"""
import bisect, collections, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prof  # noqa: E402
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "nx2"))
import hot_list  # noqa: E402

maps = prof.load_symbols()
game = next((m for m in prof.GAME_MODS if m in maps), None)
if not game:
    sys.exit("no timeLink.map (Windows) or timeLink binary (Linux) in %s: set RX_MAPS" % os.environ.get("RX_MAPS", prof.BUILD))
addrs, names = maps[game]
share = float(sys.argv[3]) if len(sys.argv) > 3 else 0.85
cap = int(sys.argv[4]) if len(sys.argv) > 4 else 1500
c = collections.Counter()
total = 0
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    head, _, st = line.rstrip("\n").partition("|")
    if not st or head.split(" ", 1)[-1].startswith("mkw_vk"):
        continue
    frames = st.split(";")
    if not frames[0].startswith(game + "+"):
        continue
    for f in frames:
        mod, _, off = f.rpartition("+")
        if mod != game:
            continue
        i = bisect.bisect_right(addrs, int(off, 16)) - 1
        n = names[i] if i >= 0 else ""
        if n.startswith("f_"):
            c[n] += 1
            total += 1
            break
out, held = hot_list.choose(c, share, cap)
open(sys.argv[2], "w").write("".join(n + "\n" for n in out))
print("%d samples in %d functions; %d functions cover %.0f%%" % (total, len(c), len(out), 100.0 * held))
