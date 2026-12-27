"""The launcher's Game settings page (launcher/Core/GameSettings.cs) against the game's Insert menu (gpu/vk/vk_menu.cpp rows): every
row that holds a value is on the page or named as staying in the game, with the menu's name, range, step, and whether it makes the
Quality preset Custom; and the presets and the Render resolution's shares are the menu's."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MENU = (ROOT / "gpu/vk/vk_menu.cpp").read_text(encoding="utf-8")
UPSCALER = (ROOT / "gpu/vk/upscaler_rows.h").read_text(encoding="utf-8")
PAGE = (ROOT / "launcher/Core/GameSettings.cs").read_text(encoding="utf-8")
STRING = r'"(?:[^"\\]|\\.)*"'
SYMBOLS = {"ur::kModels - 1": 3, "kVramBudgets - 1": 7, "fps_stats::kLevels - 1": 5, "HOS_PROMPT_N": 6}


def menu_rows():
    """key: (name, lo, hi or None, step, custom)"""
    keys = dict(re.findall(r'if \(r\.value == &opts\.(\w+)\) return "(\w+)";', MENU[MENU.index("const char* ini_key("):]))
    table = MENU[MENU.index("\nRow rows[] = {"):MENU.index("constexpr int kQuitRow")]
    table = re.sub(r"^\s*//.*$", "", table, flags=re.M)
    table = re.sub(r"\},\s*//[^\n]*", "},", table)
    rows = {}
    for body in re.findall(r"\n    \{(TAB_.*?)\},(?=\s*(?:\n    \{TAB_|\n\};|$))", table, re.S):
        texts = re.findall(STRING, body)
        fields = [f.strip() for f in re.sub(STRING, "S", body).split(",")]
        if not fields[2].startswith("&opts."):
            continue
        value, name = fields[2][6:], texts[0][1:-1]
        flags = [f for f in fields[7:] if f in ("true", "false")]
        hi = fields[4]
        rows[keys.get(value, name.lower().replace(" ", "_"))] = (
            name, int(fields[3]), int(hi) if hi.isdigit() else SYMBOLS.get(hi), int(fields[5]), len(flags) < 2 or flags[1] == "false")
    return rows


def page_rows():
    """key: (name, number (min, max, step) or None, the choices' values, custom)"""
    table = PAGE[PAGE.index("All { get; }"):PAGE.index("InGameOnly =")]
    starts = [m.start() for m in re.finditer(r"\b(?:Row|Number)\(\"", table)] + [len(table)]
    rows = {}
    for a, b in zip(starts, starts[1:]):
        body = table[a:b]
        texts = [t[1:-1] for t in re.findall(STRING, body)]
        plain = re.sub(STRING, "S", body)
        number = re.search(r"(\d+), (\d+), (\d+)(?:, S)?(?:, custom: true)?\),", plain) if body.startswith("Number") else None
        choices = [0, 1] if re.search(r",\s*OffOn\)", plain) else [int(v) for v in re.findall(r"new\((\d+),", plain)]
        # (texts: the key, the section when it is written out, the name)
        name = next(t for t in texts[1:] if t)
        rows[texts[0]] = (name, tuple(map(int, number.groups())) if number else None, choices, "custom: true" in plain)
    return rows


def main():
    menu, page = menu_rows(), page_rows()
    in_game = re.findall(r'"(\w+)"', PAGE[PAGE.index("InGameOnly ="):PAGE.index("// ---- the file")])
    assert len(menu) > 60 and len(page) > 45, (len(menu), len(page))
    assert set(menu) == set(page) | set(in_game) and not set(page) & set(in_game), \
        "add a new menu row to the launcher's GameSettings.All, or to InGameOnly: %s" % sorted(set(menu) ^ (set(page) | set(in_game)))
    special = {"output_res", "resolution", "ultrawide", "microphone"}   # (their choices are made from the file or the screen)
    for key, (name, number, choices, custom) in page.items():
        want_name, lo, hi, step, want_custom = menu[key]
        assert name == want_name, (key, name, want_name)
        if key != "quality_preset":
            assert custom == want_custom, (key, "custom", custom, want_custom)
        if number:
            assert number == (lo, hi, step), (key, number, (lo, hi, step))
        elif key == "dlss":   # (DLAA and FSR 4's native AA are the Render resolution's Native)
            assert sorted(choices) == [0, 1, 3, 4, 6] and "kUpscalers = 7" in UPSCALER
        elif key not in special:
            assert hi is not None and set(range(lo, hi + 1)) <= set(choices), (key, choices, (lo, hi))

    shares = re.search(r"constexpr int kPercent\[\] = \{([^}]*)\}", UPSCALER)[1]
    assert "Percent = { %s }" % shares in PAGE, "the Render resolution's shares: " + shares
    presets = MENU[MENU.index("void apply_preset(int p) {"):MENU.index("void apply_auto(bool keep_own) {")]
    vram = [int(v) for v in re.search(r"static const int of\[\] = \{([^}]*)\}", MENU)[1].split(",")]
    for p in range(1, 6):
        case = presets[presets.index("case %d:" % p):]
        case = case[:case.index("break;")]
        v = {k: int(re.search(r"opts\.%s = (\d+);" % k, case)[1]) for k in ("resolution", "upscale", "sharpness", "pace", "realtime", "handheld")}
        assert v["pace"] == v["realtime"] == 1
        want = "%s => (%d, %d, %d, %d, %d)," % (p if p < 5 else "_", v["resolution"], v["upscale"], v["sharpness"], v["handheld"], vram[p])
        assert want in PAGE, "preset %d: %s" % (p, want)
    print("ok: %d menu rows, %d on the launcher's page, %d in the game only" % (len(menu), len(page), len(in_game)))


if __name__ == "__main__":
    main()
