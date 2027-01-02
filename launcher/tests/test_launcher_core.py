"""The launcher's core library (Core/): tests/launcher_core compiles its sources and checks them over authored inputs, with
no game, no network and no window. The version vectors (TRACKS, ORDER, UNORDERED) are this file's own; the signed release files
are tests/fixtures/release's (made by scripts/release.py). Its scratch folder is named "ゲーム Zélda 🎮", as tests/test_utf8_paths.py's.

    python -I tests/test_launcher_core.py [--dotnet <dotnet>] [--strict] [--timeLink <checkout of HanYolo1/timeLink>]

With --timeLink it also checks what the launcher copies from timeLink: make_game.py's languages, the SDK commits the DLSS and
FSR 4 licence texts name, and the first-import player ID (CI checks out timeLink's main for it).

With no dotnet here the check is skipped (exit 0, saying why), unless --strict.
"""
import argparse
import ast
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--dotnet", "{dotnet}"]


# The version order the launcher keeps (Core/Versions.cs, docs/releases.md): (version, channel). timeLink's versions
# start at v0.1.0, and the launcher's too: one tag names both products' releases
TRACKS = [
    ("v0.1.0", "stable"), ("v0.2.0", "stable"), ("v10.0.0", "stable"),
    ("v0.2.0-rc.1", "rc"), ("v0.2.0-rc.12", "rc"),
    ("nightly-2029-c544828f", "nightly"), ("nightly-2029-c544828f-dirty", "nightly"), ("nightly-1-00000000", "nightly"),
    # (not a nightly's name: the count, then 8 lowercase hex; nor git describe's, nor a name that is no version)
    ("nightly-2029", "stable"), ("nightly-2029-c544828", "stable"), ("nightly-2029-C544828F", "stable"),
    ("nightly-x-c544828f", "stable"), ("nightly-1234567890-c544828f", "stable"),
    ("v0.2.0-rc.1-3-g1a2b3c4", "stable"), ("v0.1.0-rc.1", "rc"), ("v0.1.7", "stable"),
]
# newer, older (semver: a release candidate before its release, rc.N by number; nightlies by their count, a changed
# checkout after the build of its commit)
ORDER = [
    ("v0.2.0-rc.2", "v0.2.0-rc.1"), ("v0.2.0-rc.10", "v0.2.0-rc.9"), ("v0.2.0", "v0.2.0-rc.2"), ("v0.2.0-rc.1", "v0.1.14"),
    ("v0.1.10", "v0.1.9"), ("v1.0.0-rc.1", "v0.9.9"), ("v10.0.0", "v9.0.0"),
    ("nightly-2030-0a1b2c3d", "nightly-2029-c544828f"), ("nightly-10000-aaaaaaaa", "nightly-9999-bbbbbbbb"),
    ("nightly-2029-c544828f-dirty", "nightly-2029-c544828f"),
]
# neither newer than the other: a nightly and a release or release candidate (a nightly's name has no version in it),
# git describe's names, and a name that is no version
UNORDERED = [
    ("nightly-2029-c544828f", "v0.2.0"), ("nightly-2029-c544828f", "v0.2.0-rc.3"), ("nightly-1-aaaaaaaa", "v0.1.1"),
    ("v0.2.0", "tools"), ("v0.1.0", "dev"), ("v0.2.0-rc.3-248-gc544828f", "v0.2.0"),
    ("nightly-2029-c544828f", "dev"), ("v0.2.0", "dev"), ("nightly-2029-c544828f", "nightly"),
]

def vectors():
    return {"tracks": TRACKS, "order": ORDER, "unordered": UNORDERED}


def check_languages(timeLink):
    """Core/Languages.cs lists timeLink's make_game.py LANGUAGES, in its order (the codes --language takes)"""
    tree = ast.parse((timeLink / "nx2" / "make_game.py").read_text(encoding="utf-8"))
    want = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and len(n.targets) == 1
                and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "LANGUAGES")
    source = (ROOT / "Core" / "Languages.cs").read_text(encoding="utf-8")
    body = source[source.index("All = new[]"):source.index("};", source.index("All = new[]"))]
    have = re.findall(r'\("([^"]+)", "([^"]+)"\)', body)
    if have != [tuple(x) for x in want]:
        raise SystemExit("Core/Languages.cs differs from make_game.py's LANGUAGES:\n%s\n%s" % (have, want))


def check_licences(timeLink):
    """The DLSS and FSR 4 licences the launcher shows before a build fetches the SDKs link the commits scripts/ngx_sdk.py and
    scripts/ffx_sdk.py fetch (CONTRIBUTING.md: a change to the pinned release changes the licence text the player accepts)"""
    source = (ROOT / "App" / "ViewModels" / "SettingsStepViewModel.cs").read_text(encoding="utf-8")
    for script in ("ngx_sdk.py", "ffx_sdk.py"):
        tree = ast.parse((timeLink / "scripts" / script).read_text(encoding="utf-8"))
        commit = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and len(n.targets) == 1
                      and isinstance(n.targets[0], ast.Name) and n.targets[0].id == "COMMIT")
        if commit not in source:
            raise SystemExit("App/ViewModels/SettingsStepViewModel.cs's licence text does not name scripts/%s's COMMIT %s"
                             % (script, commit))


def check_save_user(timeLink):
    """A first import must use the player the game opens, not the emulator's profile ID."""
    host = (timeLink / "host" / "nn_applet.c").read_text(encoding="utf-8")
    uid = re.search(r"user_uid\[2\]\s*=\s*\{\s*0x([0-9a-fA-F]+)ULL,\s*0x([0-9a-fA-F]+)ULL\s*\}", host)
    if uid is None:
        raise SystemExit("timeLink's user_uid changed: review the first-import save destination.")
    expected = f"{int(uid[2], 16):016x}{int(uid[1], 16):016x}"
    source = (ROOT / "Core" / "Saves.cs").read_text(encoding="utf-8")
    if f'UserId = "{expected}"' not in source:
        raise SystemExit("Core/Saves.cs's UserId differs from timeLink's player: " + expected)


def check_forecast(timeLink):
    """What Core/BuildHistory.cs reads of make_game.py's work and game folders, to say how long a build takes"""
    source = (ROOT / "Core" / "BuildHistory.cs").read_text(encoding="utf-8")
    tools = (timeLink / "nx2" / "make_game.py").read_text(encoding="utf-8")
    for text in ("build_times.json", ".lift_key", ".timeLink_romfs", ".timeLink_exefs", "unpacked by this builder: ", "compile_seconds"):
        if text not in source or text not in tools:
            raise SystemExit("Core/BuildHistory.cs and nx2/make_game.py do not both name %r" % text)
    if "TIMES_FORMAT = 1\n" not in tools:
        raise SystemExit("make_game.py's build_times.json has another format: review Core/BuildHistory.cs")


def check_translations():
    """The catalogs' texts are the window's, with their placeholders and plural forms (scripts/translations.py). A text a catalog
    lacks shows in English: said, not a failure"""
    sys.path.insert(0, str(ROOT / "scripts"))
    import translations
    _, faults, lacking = translations.check()
    for code, texts in lacking.items():
        if texts:
            print("translations: Core/Lang/%s.json lacks %d texts (they show in English)" % (code, len(texts)))
    if faults:
        raise SystemExit("translations (python -I scripts/translations.py):\n" + "\n".join(faults[:40]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dotnet", default=None)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--timeLink", type=Path, default=None)
    args = parser.parse_args()
    check_translations()
    # (vendored in timeLink: the checkout it copies from is the repository this launcher sits in)
    host = args.timeLink or (ROOT.parent if (ROOT.parent / "nx2" / "make_game.py").is_file() else None)
    if host:
        check_languages(host)
        check_licences(host)
        check_save_user(host)
        check_forecast(host)
    elif args.strict:
        raise SystemExit("--strict needs --timeLink <checkout of HanYolo1/timeLink>")
    dotnet = args.dotnet or shutil.which("dotnet") or (str(Path.home() / ".dotnet" / "dotnet")
                                                       if (Path.home() / ".dotnet" / "dotnet").is_file() else None)
    if not dotnet:
        if args.strict:
            raise SystemExit("no dotnet found (pass --dotnet)")
        print("skipped: no dotnet here (pass --dotnet <path>)")
        return
    env = dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1", DOTNET_SKIP_FIRST_TIME_EXPERIENCE="1")
    if not env.get("DOTNET_ROOT") and os.path.isabs(dotnet):
        env["DOTNET_ROOT"] = os.path.dirname(os.path.realpath(dotnet))
    with tempfile.TemporaryDirectory(prefix="launcher-core-") as folder:
        root = Path(folder)
        (root / "vectors.json").write_text(json.dumps(vectors(), ensure_ascii=False), encoding="utf-8")
        out = root / "build"
        subprocess.run([dotnet, "build", str(ROOT / "tests" / "launcher_core" / "LauncherCoreTests.csproj"), "--configuration", "Release",
                        "--artifacts-path", str(out), "--disable-build-servers", "-nologo", "-v:q"], cwd=root, env=env, check=True)
        dll = next((out / "bin").rglob("LauncherCoreTests.dll"))
        scratch = root / "ゲーム Zélda 🎮"
        subprocess.run([dotnet, str(dll), str(root / "vectors.json"), str(ROOT / "tests" / "fixtures"), str(scratch)],
                       cwd=root, env=env, check=True, timeout=300)


if __name__ == "__main__":
    sys.exit(main())
