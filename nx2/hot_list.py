"""(timelink) Which lifted functions are compiled at -O2, together (work/hot_funcs.txt, the lift's A64_HOT_FUNCS): chosen from how
often each was seen running, by scripts/hotlist.py from a developer's all-thread sample, or by make_game.py from the recording
a player made while playing (host/hot_record.c, TIMELINK_HOT_RECORDING). Both hold addresses in the game and counts, no game code,
and both stay on the PC they were made on.
"""
import collections
import os
import re

HEAD = "timeLink hot code 1"   # (host/hot_record.h)
MARK = "# made from this PC's recording (nx2/hot_list.py)"   # (the list's first line: the lift reads the lines that start with f_)
LINE = re.compile(r"(f_[0-9a-f]{8}) (\d{1,18})")
SHARE, MOST = 0.85, 1500
# (fewer samples than this say little about which code is hot: about two minutes of play)
ENOUGH = 30000
# (the game's Zstd decoder: the job loop's f_80115bf0 -> f_80115c80 tree. It runs while areas load and stream, which a play
# profile seldom samples, so it fell to the cold -O1 chunks. At the hot flags a whole decode takes 16% less time and the
# code is no bigger; the functions match Unicorn on every register and written page either way. Listed whatever the profile says)
ZSTD_DECODER = ("f_80115c80 f_80109790 f_80113880 f_80116490 f_801099a0 f_8010b160 f_8010ffc0 f_801102e0 f_80110860 "
                "f_801117a0 f_80112880 f_80113080 f_801156e0 f_80115880 f_8010ad60 f_834ab610 f_834abda0 f_834ab4a0 "
                "f_834ac0b0 f_834ac110 f_834ac2a0 f_8572f040").split()


def stay_cold():
    """The functions whose patch replaces a float helper's call (nx2/oot_patches.py): the lift writes those calls differently in a
    hot function (a64_lift.hot_text), the patch would not find its place, and above 60 fps the game would run too fast"""
    import oot_patches
    heads = [s[0] for s in oot_patches.STEP_SITES] + [oot_patches.TURN_RATE_HEAD]
    return {re.match(r"void (f_[0-9a-f]{8})\(", h).group(1) for h in heads}


def choose(counts, share=SHARE, most=MOST):
    """The functions that make up the first <share> of the samples, hottest first, and the Zstd decoder's: (names, the share of
    the samples they hold)"""
    total = sum(counts.values())
    cold = stay_cold()
    out, acc = [], 0
    for name, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        if acc >= share * total or len(out) >= most:
            break
        if name not in cold:
            out.append(name)
            acc += n
    have = set(out)
    return out + [n for n in ZSTD_DECODER if n not in have], acc / max(1, total)


def read_recording(path):
    """({function: samples}, seconds of play) of host/hot_record.c's file; ValueError when it is not one"""
    with open(path, encoding="ascii", errors="replace") as f:
        lines = f.read().split("\n")
    seconds = re.fullmatch(r"seconds (\d{1,18})", lines[1]) if len(lines) > 1 else None
    if lines[0] != HEAD or not seconds:
        raise ValueError("not a recording of timeLink's")
    counts = collections.Counter()
    for line in lines[2:]:
        m = LINE.fullmatch(line)
        if m:
            counts[m.group(1)] += int(m.group(2))
    return counts, int(seconds.group(1))


def use_recording(recording, work, log=print):
    """work/hot_funcs.txt from the recording, for a build; without one (None, unreadable, too short) the list an earlier recording
    left there goes, and a developer's own list stays. True when the build has a list from the recording"""
    path = os.path.join(work, "hot_funcs.txt")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            old = f.read()
    except FileNotFoundError:
        old = None
    if old is not None and not old.startswith(MARK):
        return False   # (a developer's)
    names = []
    if recording:
        try:
            counts, seconds = read_recording(recording)
            total = sum(counts.values())
            if total < ENOUGH:
                log("the recording of the game's busiest code is too short (%d samples of %d, %d minutes): not used"
                    % (total, ENOUGH, seconds // 60))
            else:
                names, held = choose(counts)
                log("the recording of the game's busiest code: %d minutes of play, %d functions hold %.0f%% of it: compiled at the "
                    "higher level, which makes this build take longer" % (seconds // 60, len(names), 100 * held))
        except (OSError, ValueError) as e:
            log("the recording of the game's busiest code could not be read (%s): not used" % e)
    new = "".join(n + "\n" for n in [MARK] + names) if names else None
    if new is None:
        if old is not None:
            os.remove(path)
    elif new != old:
        with open(path + ".new", "w", encoding="utf-8", newline="\n") as f:
            f.write(new)
        os.replace(path + ".new", path)
    return new is not None
