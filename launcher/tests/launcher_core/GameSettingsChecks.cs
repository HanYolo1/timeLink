using TimeLinkLauncher.Core;

static partial class Program
{
    /// The game's settings changed from the launcher (GameSettings): what a change writes, with the rows the menu changes along with
    /// it, the choices offered, and the file's other lines kept. (tests/test_launcher_game_settings.py compares the rows themselves
    /// with the game's menu)
    static void GameSettingsChecks()
    {
        static GameSetting Row(string key) => GameSettings.All.Single(s => s.Key == key);
        static string Set(string text, string key, int value) =>
            GameSettings.Apply(text, GameSettings.Change(GameSettings.Parse(text), Row(key), value)).ReplaceLineEndings("\n");
        static int Now(string text, string key) => GameSettings.Value(GameSettings.Parse(text), Row(key));
        static int[] Offered(string text, string key, GameSettingsPc? pc = null) =>
            GameSettings.ChoicesOf(GameSettings.Parse(text), Row(key), pc ?? new()).Select(c => c.Value).ToArray();

        Require(GameSettings.All.Select(s => s.Key).Distinct().Count() == GameSettings.All.Count, "Each setting is listed once.");

        // the file: the changed line alone, in its place; line ends, comments, bindings and unknown lines kept
        Require(GameSettings.Apply("# mine\r\nvsync=0\r\nkey_a=30,0\r\nfuture=7\r\n", new Dictionary<string, string?> { ["vsync"] = "1" })
                == "# mine\r\nvsync=1\r\nkey_a=30,0\r\nfuture=7\r\n", "A change replaces its line and keeps every other, CRLF too.");
        Require(GameSettings.Apply("vsync=0\nvsync=2\nmicrophone_device=x\n", new Dictionary<string, string?> { ["vsync"] = "1", ["microphone_device"] = null, ["new"] = "3" })
                == "vsync=1\nnew=3\n", "A key's lines become one, a null removes it, a missing one is added.");
        Require(GameSettings.Change(GameSettings.Parse("vsync=1\n"), Row("vsync"), 1).Count == 0, "The value it has already changes nothing.");

        // the preset: Custom after a scaling row, left alone by the others
        const string balanced = "quality_preset=3\nsharpness=30\nvolume=100\nvram_budget=3\nmemory_budget=3\n";
        Require(Set(balanced, "sharpness", 50) == "quality_preset=0\nsharpness=50\nvolume=100\nvram_budget=3\nmemory_budget=3\n",
                "A scaling row makes the preset Custom, its memory limits kept.");
        Require(Set(balanced, "volume", 45) == balanced.Replace("volume=100", "volume=45"), "The volume leaves the preset.");
        Require(Set(balanced, "vram_budget", 4) == balanced.Replace("vram_budget=3\nmemory_budget=3", "vram_budget=4\nmemory_budget=0"),
                "A VRAM budget of the player's is marked theirs (memory_budget=0).");
        const string all = "quality_preset=0\ndlss=1\nresolution=3\nupscaling=0\nsharpness=0\nframe_pacing=0\ngame_speed=0\nhandheld_profile=0\nvram_budget=0\nmemory_budget=0\n";
        Require(Set(all, "quality_preset", 1) == "quality_preset=1\ndlss=1\nresolution=4\nupscaling=2\nsharpness=30\nframe_pacing=1\ngame_speed=1\nhandheld_profile=1\nvram_budget=1\nmemory_budget=1\n",
                "Minimum (4GB) sets the rows the menu's does.");
        Require(Set(all, "quality_preset", 5).Contains("resolution=9\n") && Set(all.Replace("dlss=1", "dlss=0"), "quality_preset", 5).Contains("resolution=1\n"),
                "A preset's 100% is DLSS's nearest step, 92%.");
        Require(Set("quality_preset=3\nauto_for=12ab\nauto_tuned=12ab\nauto_steps=1,0\nmemory_budget=0\n", "quality_preset", 6) == "quality_preset=6\nmemory_budget=1\n",
                "Auto forgets what it was chosen for, so the game chooses again at its start.");

        // the Upscaler and the Render resolution: Native is the engine's own value
        Require(Now("dlss=2\nresolution=3\n", "dlss") == 1 && Now("dlss=2\nresolution=3\n", "resolution") == GameSettings.Native
                && Now("dlss=5\n", "dlss") == 4 && Now("dlss=1\nresolution=1\n", "resolution") == 9 && Now("dlss=0\nresolution=5\n", "resolution") == 4,
                "DLAA shows as DLSS at Native, FSR 4's native AA as FSR 4; a share the engine lacks as its nearest.");
        Require(Set("dlss=1\nresolution=3\n", "resolution", GameSettings.Native) == "dlss=2\nresolution=3\n"
                && Set("dlss=2\nresolution=3\n", "resolution", 4) == "dlss=1\nresolution=4\n"
                && Set("dlss=2\nresolution=3\n", "dlss", 4) == "dlss=5\nresolution=3\n" && Set("dlss=2\nresolution=3\n", "dlss", 0) == "dlss=0\nresolution=3\n",
                "Native in and out moves the Upscaler and keeps the share.");
        Require(Offered("dlss=0\nresolution=0\n", "resolution").SequenceEqual(new[] { 0, 1, 2, 3, 4 })
                && Offered("dlss=1\nresolution=0\n", "resolution").Contains(GameSettings.Native), "The steps are the Upscaler's.");
        Require(!Offered("dlss=0\n", "dlss", new(Dlss: false)).Contains(1) && Offered("dlss=1\n", "dlss", new(Dlss: false)).Contains(1)
                && !Offered("dlss=0\n", "dlss", new(Gpus: new[] { SystemInfo.Amd })).Contains(1) && Offered("dlss=0\n", "dlss").Contains(1)
                && !Offered("dlss=0\n", "dlss", new(Fsr4: false)).Contains(4),
                "DLSS and FSR 4 are offered where the build and the PC can have them, and a saved one always shows.");

        // the output: sizes, and the aspect ratio
        const int wide = 3440 << 16 | 1440, qhd = 2560 << 16 | 1440;
        Require(Now("output_res=3440x1440\n", "output_res") == wide && Now("output_res=1\n", "output_res") == qhd
                && Now("output_res=99999x1\n", "output_res") == (2048 << 16 | 1152), "An output is a size, an old file's number too; not one, the game's.");
        Require(Set("ultrawide=1\noutput_res=2560x1440\n", "output_res", wide) == "ultrawide=1\noutput_res=3440x1440\n", "A size is saved as the size.");
        Require(Now("ultrawide=1\noutput_res=3440x1440\n", "ultrawide") == GameSettings.OwnShape
                && Set("ultrawide=1\noutput_res=3440x1440\n", "ultrawide", 0) == "ultrawide=0\noutput_res=2560x1440\n"
                && Set("ultrawide=1\noutput_res=2560x1440\n", "ultrawide", 0) == "ultrawide=0\noutput_res=2560x1440\n",
                "Another shape than the size's own moves the size to 16:9.");
        Require(Offered("output_res=1000x640\n", "output_res", new(ScreenWidth: 3456, ScreenHeight: 2160)) is var sizes
                && sizes.Contains(1000 << 16 | 640) && sizes.Contains(3456 << 16 | 2160), "The player's own size and the screen's are offered.");

        // a microphone by its name, a value of a newer game
        Require(Set("microphone=3\nmicrophone_device=USB Mic\n", "microphone", 0) == "microphone=0\n", "Off wins over a microphone kept by its name.");
        Require(GameSettings.ChoicesOf(GameSettings.Parse("frame_generation=12\n"), Row("frame_generation"), new())[^1].Value == 12,
                "A value the launcher does not know is shown, not replaced.");

        // who makes the frames: DLSS FG by its name where it may run, FSR 3.1 FG beside it, and in its place where it cannot
        string Makers(GameSettingsPc pc, int now = 0) => string.Join(" ", GameSettings.ChoicesOf(GameSettings.Parse($"frame_generation_by={now}\n"),
            Row("frame_generation_by"), pc).Select(c => c.Value + ":" + c.Text));
        Require(Makers(new(Dlss: true)) == "0:DLSS FG 1:Built-in FG 2:FSR 3.1 FG" && Makers(new(Dlss: false)) == "0:FSR 3.1 FG 1:Built-in FG"
                && Makers(new(Gpus: new[] { SystemInfo.Amd })) == "0:FSR 3.1 FG 1:Built-in FG"
                && Makers(new(Dlss: true, Fsr3Fg: false)) == "0:DLSS FG 1:Built-in FG" && Makers(new(Dlss: false, Fsr3Fg: false)) == "0:Auto 1:Built-in FG",
                "Frame generation by: " + Makers(new(Dlss: true)));
        string? Missing(string key, GameSettingsPc pc) => GameSettings.MissingNote(GameSettings.Parse("dlss=0\n"), Row(key), pc);
        Require(Missing("dlss", new(Dlss: false)) != null && Missing("frame_generation_by", new(Dlss: false)) != null && Missing("dlss", new(Dlss: true)) == null
                && Missing("dlss", new(Dlss: false, Gpus: new[] { SystemInfo.Amd })) == null && Missing("vsync", new(Dlss: false)) == null,
                "A build without DLSS says why it is not in the list.");

        // which rows show
        bool Shown(string text, string key, GameSettingsPc? pc = null) => GameSettings.Shown(GameSettings.Parse(text), Row(key), pc ?? new());
        Require(!Shown("options_version=6\n", "vsync") && Shown("options_version=6\nvsync=0\n", "vsync"), "A row the version has not is not shown.");
        Require(!Shown("options_version=4\nmenu_shortcut=0\n", "menu_shortcut") && Shown("options_version=5\nmenu_shortcut=0\n", "menu_shortcut"),
                "Nor one the game would move at its start.");
        Require(!Shown("hdr=0\nhdr_paper_white=200\n", "hdr_paper_white") && Shown("hdr=1\nhdr_paper_white=200\n", "hdr_paper_white")
                && !Shown("hdr=1\nhdr_tone_mapper=0\n", "hdr_tone_mapper") && Shown("hdr=2\nhdr_tone_mapper=0\n", "hdr_tone_mapper")
                && !Shown("dlss=3\ndlss_model=0\n", "dlss_model") && Shown("dlss=2\ndlss_model=0\n", "dlss_model")
                && !Shown("nvidia_reflex=0\n", "nvidia_reflex", new(Gpus: new[] { SystemInfo.Amd })), "HDR's, DLSS's and the makers' rows only where they apply.");

        // saving
        var path = Path.Combine(Folder("game-settings"), SettingsCarry.FileName);
        File.WriteAllText(path, "compile_shaders=1\n");
        Require(GameSettings.Load(path, out var usable) == null && usable, "make_game.py's file alone: the game has not chosen settings yet.");
        File.WriteAllText(path, "vsync=0\nvolume=50\n");
        var edit = new Dictionary<string, string?> { ["vsync"] = "1" };
        Require(!GameSettings.Save(path, edit, () => true) && File.ReadAllText(path) == "vsync=0\nvolume=50\n", "Nothing is written while the game runs.");
        File.WriteAllText(path, "vsync=0\nvolume=70\n");   // (the game's own change since the page read it)
        Require(GameSettings.Save(path, edit, () => false) && File.ReadAllText(path) == "vsync=1\nvolume=70\n", "The change goes into the file as it is now.");
        File.Delete(path);
        Require(!GameSettings.Save(path, edit, () => false) && !File.Exists(path), "A file that is gone is not made again.");
    }
}
