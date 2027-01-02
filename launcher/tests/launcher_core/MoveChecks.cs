using TimeLinkLauncher.Core;

/// A portable launcher moved (Core/HomeMove.cs): on one drive and to another, cut short, undone, refused; and a folder moved by hand
static partial class Program
{
    /// A portable launcher in root/Downloads with a build in its data and one elsewhere, other files beside it; its program
    static string MoveHome(string root)
    {
        var from = Path.Combine(root, "Downloads");
        var program = Path.Combine(from, LauncherLayout.ProgramName);
        var data = Path.Combine(from, LauncherLayout.PortableData);
        Touch(program, "MZ launcher");
        Touch(SelfUpdate.Backup(program), "MZ older");
        Touch(Path.Combine(from, LauncherLayout.PortableMarker), "");
        Touch(Path.Combine(from, "holiday.jpg"), "the player's");
        Touch(Path.Combine(data, "builds", "v1.0.0", "bin", "timeLink.exe"), "game", new DateTime(2026, 5, 4, 3, 2, 1));
        Touch(Path.Combine(data, "user", "save", "id", "slot_00", "progress.sav"), "a save");
        Directory.CreateDirectory(Path.Combine(data, "work", "empty"));
        var home = new LauncherHome(data) { Portable = true };
        Require(HomeMove.Follow(home) == null, "A first start: nothing moved, its place noted.");
        var builds = BuildRegistry.Load(home.Builds);
        builds.Add(Path.Combine(data, "builds", "v1.0.0"), "v1.0.0", null).Nup = Path.Combine(from, "game.nup");
        builds.Add(Path.Combine(root, "elsewhere"), "v0.9.0", null, makeDefault: true);
        builds.Add(data + "-not", "v0.8.0", null);
        builds.Save();
        var s = new LauncherSettings { Work = Path.Combine(data, "work"), BuildsFolder = Path.Combine(root, "elsewhere"), Nup = Path.Combine(data, "game.nup") };
        s.SeenCrashLogs[Path.Combine(data, "builds", "v1.0.0")] = 7;
        s.Save(home.Settings);
        return program;
    }

    /// The launcher in folder starts, its data was in was: what it keeps is there, and its lists name it
    static void MovedTo(string folder, string was, string root, string how)
    {
        var data = Path.Combine(folder, LauncherLayout.PortableData);
        var program = Path.Combine(folder, LauncherLayout.ProgramName);
        var layout = LauncherLayout.Of(Platform.Windows, program, _ => null);
        var home = LauncherHome.Resolve(Platform.Windows, _ => null, layout);
        Require(File.ReadAllText(program) == "MZ launcher" && home.Portable && home.Root == data, how + ": the launcher, still portable, with its data beside it.");
        Require(HomeMove.Follow(home) == was && HomeMove.Follow(home) == null, how + ": its first start says where it was, the next one nothing.");
        var game = Path.Combine(data, "builds", "v1.0.0");
        var builds = BuildRegistry.Load(home.Builds);
        Require(builds.Builds.Select(b => b.Folder).SequenceEqual(new[] { game, Path.Combine(root, "elsewhere"), was + "-not" })
                && builds.Default!.Version == "v0.9.0" && GameFolder.IsBuilt(builds.Builds[0].Folder, Platform.Windows)
                && builds.Builds[0].Nup == Path.Combine(root, "Downloads", "game.nup"),
                how + ": the builds in the data are found, those elsewhere and the default as they were.");
        var s = LauncherSettings.Load(home.Settings);
        Require(s.Work == Path.Combine(data, "work") && s.BuildsFolder == Path.Combine(root, "elsewhere") && s.Nup == Path.Combine(data, "game.nup")
                && s.SeenCrashLogs.Single().Key == game, how + ": the settings' folders too.");
        Require(File.ReadAllText(Path.Combine(home.PortableUser, "save", "id", "slot_00", "progress.sav")) == "a save"
                && Directory.Exists(Path.Combine(data, "work", "empty"))
                && File.GetLastWriteTime(Path.Combine(game, "bin", "timeLink.exe")) == new DateTime(2026, 5, 4, 3, 2, 1),
                how + ": the saves, empty folders and the files' times.");
    }

    static void MoveChecks()
    {
        static bool Idle() => false;
        foreach (var copies in new[] { false, true })
        {
            var how = copies ? "To another drive" : "On one drive";
            var root = Folder("move " + copies);
            var program = MoveHome(root);
            var from = Path.GetDirectoryName(program)!;
            var data = Path.Combine(from, LauncherLayout.PortableData);
            var picked = Path.Combine(root, "Games");
            Touch(Path.Combine(picked, "other game.txt"));

            // (undone at each point: all as it was, and it starts as if nothing had been tried)
            foreach (var moved in new[] { false, true })
            {
                var tried = HomeMove.Prepare(program, picked, !copies, _ => null);
                HomeMove.PlaceProgram(tried);
                Require(!File.Exists(Path.Combine(tried.To, LauncherLayout.PortableMarker)), how + ": the program alone is not portable yet.");
                if (moved) HomeMove.MoveData(tried, Idle);
                HomeMove.Undo(tried);
                Require(!Directory.Exists(tried.To) && File.Exists(Path.Combine(from, LauncherLayout.PortableMarker))
                        && !Directory.EnumerateDirectories(from).Any(d => d != data)
                        && HomeMove.Follow(new LauncherHome(data) { Portable = true }) == null
                        && File.Exists(Path.Combine(data, "builds", "v1.0.0", "bin", "timeLink.exe")), how + $": undone (data moved: {moved}).");
            }

            var plan = HomeMove.Prepare(program, picked, !copies, _ => null);
            Require(plan.To == Path.Combine(picked, "timeLink") && plan.Copies == copies, how + ": a folder with files in it gets a timeLink folder.");
            HomeMove.PlaceProgram(plan);
            Throws<MoveRefused>(() => HomeMove.MoveData(plan, () => true), how + ": moved while a game runs.");
            Require(Directory.Exists(data), how + ": refused, the data stays.");
            var last = 0.0;
            HomeMove.MoveData(plan, Idle, p => last = p);
            HomeMove.Finish(plan);
            Require(!Directory.Exists(data) && !File.Exists(Path.Combine(from, LauncherLayout.PortableMarker))
                    && File.ReadAllText(Path.Combine(from, "holiday.jpg")) == "the player's"
                    && File.ReadAllText(SelfUpdate.Backup(plan.NewProgram)) == "MZ older", how + ": the old folder keeps what is not the launcher's.");
            Require(copies == (last == 1.0) && (HomeMove.OldCopyOf(data) == (copies ? Path.Combine(from, HomeMove.OldCopy) : null)),
                    how + ": a copy says how far it is, and its original is kept under another name.");
            if (copies)
                Require(File.ReadAllText(Path.Combine(from, HomeMove.OldCopy, "user", "save", "id", "slot_00", "progress.sav")) == "a save", "The old copy has its saves.");
            MovedTo(plan.To, data, root, how);
        }

        // (moved by hand, or a stick with another letter)
        {
            var root = Folder("move by hand");
            var from = Path.GetDirectoryName(MoveHome(root))!;
            var to = Path.Combine(root, "USB");
            Directory.Move(from, to);
            MovedTo(to, Path.Combine(from, LauncherLayout.PortableData), root, "By hand");
        }

        // (a copy stopped, or its original changed under it: the original as it was, the next try clean)
        {
            var root = Folder("move stopped");
            var program = MoveHome(root);
            var data = Path.Combine(root, "Downloads", LauncherLayout.PortableData);
            var save = Path.Combine(data, "user", "save", "id", "slot_00", "progress.sav");
            var to = Path.Combine(root, "new");
            using var stop = new CancellationTokenSource();
            var plan = HomeMove.Prepare(program, to, false, _ => null);
            HomeMove.PlaceProgram(plan);
            Throws<OperationCanceledException>(() => HomeMove.MoveData(plan, Idle, _ => stop.Cancel(), stop.Token), "A cancelled copy went on.");
            HomeMove.Undo(plan);
            Require(!Directory.Exists(to) && File.ReadAllText(save) == "a save", "Cancelled: nothing left, the original whole.");
            plan = HomeMove.Prepare(program, to, false, _ => null);
            HomeMove.PlaceProgram(plan);
            Throws<MoveRefused>(() => HomeMove.MoveData(plan, Idle, p => { if (p >= 1) File.WriteAllText(save, "a newer save"); }), "A save made during the copy was lost.");
            HomeMove.Undo(plan);
            Require(File.ReadAllText(save) == "a newer save", "The newer save is where the launcher starts.");
            // (the PC off in the copy: its leftovers don't stop the next try)
            Touch(Path.Combine(to, LauncherLayout.ProgramName), "MZ lau");
            Touch(Path.Combine(to, HomeMove.Partial, "half"), "h");
            plan = HomeMove.Prepare(program, to, false, _ => null);
            HomeMove.PlaceProgram(plan);
            HomeMove.MoveData(plan, Idle);
            Require(plan.To == to && !Directory.Exists(Path.Combine(to, HomeMove.Partial)) && !File.Exists(Path.Combine(plan.NewData, "half"))
                    && File.ReadAllText(plan.NewProgram) == "MZ launcher", "A copy cut short is made again.");
        }

        {
            var root = Folder("move refused");
            var program = MoveHome(root);
            var from = Path.GetDirectoryName(program)!;
            Touch(Path.Combine(root, "full", "timeLink", "a file"));
            Throws<MoveRefused>(() => HomeMove.Prepare(program, from), "Moved to where it is.");
            Throws<MoveRefused>(() => HomeMove.Prepare(program, Path.Combine(root, "full")), "Moved over other files.");
            Throws<MoveRefused>(() => HomeMove.Prepare(program, Path.Combine(from, LauncherLayout.PortableData, "in")), "Moved into its own data.");
            Throws<MoveRefused>(() => HomeMove.Prepare(program, Path.Combine(root, new string('x', 101))), "Moved to a path too long for the game.");
            Throws<MoveRefused>(() => HomeMove.Prepare(program, Path.Combine(root, "small"), false, _ => 1000), "Copied to a drive with no room.");
            if (!OperatingSystem.IsWindows())
            {
                File.CreateSymbolicLink(Path.Combine(from, LauncherLayout.PortableData, "link"), from);
                Throws<MoveRefused>(() => HomeMove.Prepare(program, Path.Combine(root, "small"), false, _ => null), "A link copied.");
            }
        }
    }
}
