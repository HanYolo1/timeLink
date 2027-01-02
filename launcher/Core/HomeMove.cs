namespace TimeLinkLauncher.Core;

/// Why a move was refused (HomeMove): the text is for the player
public sealed class MoveRefused(string message) : Exception(message);

/// A portable launcher moved to another folder: the program, its "portable" file and its data folder (LauncherLayout), with the
/// builds, the saves and the build files in it. Settings' Move button does it (Prepare, PlaceProgram, MoveData, Undo or Finish);
/// a folder moved by hand, or a USB stick with another drive letter, is caught by the next start (Follow).
///
/// builds.json and settings.json name folders by their full path. &lt;data&gt;/home-path.txt says where the data was when they were
/// written: a start that finds itself somewhere else puts the new place in them. So the move changes no path itself, and one cut
/// short at any point leaves a launcher that starts with its builds: the old one until the data has moved, then the new one.
///
/// On one drive the data folder is renamed, whole or not at all. To another drive it is copied, checked against the original, and
/// only then named; the original is never deleted, but renamed to say what it is (OldCopy).
public static class HomeMove
{
    public const string PathName = "home-path.txt";
    /// A copy to another drive under way: not a data folder yet
    public const string Partial = LauncherLayout.PortableData + ".moving";
    public const string OldCopy = LauncherLayout.PortableData + " (old copy)";
    /// The folder's longest path that is taken: the game opens its files by paths of at most 260 characters (MAX_PATH)
    public const int LongestFolder = 100;
    /// What stays free on the other drive after a copy
    const long Spare = 1L << 30;

    /// Program: the launcher's file now; To: the folder it goes to (made by the move); Bytes: what is copied, null on the same drive
    public sealed record Plan(string Program, string To, long? Bytes)
    {
        public string From => Path.GetDirectoryName(Program)!;
        public string NewProgram => Path.Combine(To, Path.GetFileName(Program));
        public string Data => Path.Combine(From, LauncherLayout.PortableData);
        public string NewData => Path.Combine(To, LauncherLayout.PortableData);
        public bool Copies => Bytes != null;
        /// The folder was not there before the move
        internal bool Made { get; set; }
        internal bool Placed { get; set; }
        internal bool Moved { get; set; }
        /// What the original is called now, after a copy
        internal string? Aside { get; set; }
    }

    static bool Windows => OperatingSystem.IsWindows();
    static StringComparison Same => Windows ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal;

    static string Full(string path) => Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));

    static bool Within(string folder, string path) =>
        path.Equals(folder, Same)
        || path.StartsWith(Path.EndsInDirectorySeparator(folder) ? folder : folder + Path.DirectorySeparatorChar, Same);

    /// Nothing in folder, or only what a copy cut short left there (the program and the unfinished copy)
    static bool Empty(string folder, string program)
    {
        if (!Directory.Exists(folder)) return true;
        var names = Directory.EnumerateFileSystemEntries(folder).Select(e => Path.GetFileName(e)).ToList();
        return names.Count == 0 || (names.Contains(Partial) && names.All(n => n == Partial || n.Equals(program, Same)));
    }

    /// Where a move to the folder the player picked goes: that folder when it is empty, else a timeLink folder in it. Refused
    /// (MoveRefused) when it can't take it. sameDrive: whether the data can be renamed there (null: the two have one root)
    public static Plan Prepare(string program, string picked, bool? sameDrive = null, Func<string, long?>? free = null)
    {
        program = Path.GetFullPath(program);
        var from = Path.GetDirectoryName(program)!;
        var name = Path.GetFileName(program);
        var to = Full(picked);
        if (to.Equals(Full(from), Same)) throw new MoveRefused(Tr.T("The launcher is in this folder already."));
        if (File.Exists(to) || !Empty(to, name)) to = Path.Combine(to, "timeLink");
        if (File.Exists(to) || !Empty(to, name)) throw new MoveRefused(Tr.F("{0} already has files in it. Choose an empty folder.", to));
        if (Within(Path.Combine(from, LauncherLayout.PortableData), to))
            throw new MoveRefused(Tr.T("This folder is inside the launcher's own data. Choose one outside it."));
        if (to.Length > LongestFolder) throw new MoveRefused(Tr.F("{0} is too long. Choose a folder with a shorter path.", to));
        if (sameDrive ?? string.Equals(Path.GetPathRoot(from), Path.GetPathRoot(to), Same)) return new Plan(program, to, null);
        var data = Path.Combine(from, LauncherLayout.PortableData);
        var bytes = Files(data).Sum(f => f.Length);
        if ((free ?? Disk.FreeBytes)(to) is { } have && have < bytes + Spare)
            throw new MoveRefused(Tr.F("The move needs {0} free on that drive, and {1} is free.", Durations.Size(bytes + Spare), Durations.Size(have)));
        return new Plan(program, to, bytes);
    }

    /// The program copied to the new folder, for its check (SelfUpdate.SelfCheckAsync) before the data goes. Without its "portable"
    /// file, which comes with the data: until then it is not a launcher with an empty home
    public static void PlaceProgram(Plan plan)
    {
        plan.Made = !Directory.Exists(plan.To);
        Directory.CreateDirectory(plan.To);
        plan.Placed = true;
        File.Copy(plan.Program, plan.NewProgram, overwrite: true);
    }

    /// The data moved, and the "portable" file with it. running: whether a game runs. progress: the copy (0..1)
    public static void MoveData(Plan plan, Func<bool> running, Action<double>? progress = null, CancellationToken cancel = default)
    {
        if (running()) throw new MoveRefused(Tr.T("Close timeLink first."));
        // (the paths in the lists are this folder's: written before the data can be anywhere else)
        Record(plan.Data);
        if (!plan.Copies)
        {
            Mark(plan);
            Rename(plan.Data, plan.NewData);
            plan.Moved = true;
            return;
        }
        var partial = Path.Combine(plan.To, Partial);
        Toolchains.DeleteTree(partial);
        try
        {
            CopyTree(plan.Data, partial, plan.Bytes ?? 0, progress, cancel);
            // (a game started and closed meanwhile saved into the original)
            if (running() || !SameFiles(plan.Data, partial)) throw new MoveRefused(Tr.T("Some files changed while they were copied. Close timeLink and try again."));
            cancel.ThrowIfCancellationRequested();
            Mark(plan);
            Rename(partial, plan.NewData);
            plan.Moved = true;
        }
        catch
        {
            try { Toolchains.DeleteTree(partial); } catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
            throw;
        }
        // (the copy is whole: an original that can't be renamed now, open in the file manager, keeps its name)
        var old = Path.Combine(plan.From, OldCopy);
        for (var n = 2; Path.Exists(old); n++) old = Path.Combine(plan.From, $"{OldCopy} {n}");
        try
        {
            Rename(plan.Data, old);
            plan.Aside = old;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
    }

    static void Mark(Plan plan) =>
        File.Copy(Path.Combine(plan.From, LauncherLayout.PortableMarker), Path.Combine(plan.To, LauncherLayout.PortableMarker), overwrite: true);

    /// Everything as it was: the data back at its old place, nothing left at the new one. Only before the new launcher started
    public static void Undo(Plan plan)
    {
        if (plan.Aside is { } old) Rename(old, plan.Data);
        plan.Aside = null;
        if (plan.Moved && plan.Copies) Toolchains.DeleteTree(plan.NewData);   // (the copy; the original is at its place)
        else if (plan.Moved) Rename(plan.NewData, plan.Data);
        plan.Moved = false;
        if (!plan.Placed) return;
        File.Delete(plan.NewProgram);
        File.Delete(Path.Combine(plan.To, LauncherLayout.PortableMarker));
        plan.Placed = false;
        if (plan.Made && !Directory.EnumerateFileSystemEntries(plan.To).Any()) Directory.Delete(plan.To);
    }

    /// The new launcher runs: what the old folder still has of the launcher goes, but for the running program, which the caller
    /// deletes once it has ended. The launcher an update replaced (SelfUpdate.Backup) goes along, for --rollback
    public static void Finish(Plan plan)
    {
        File.Delete(Path.Combine(plan.From, LauncherLayout.PortableMarker));
        var backup = SelfUpdate.Backup(plan.Program);
        if (File.Exists(backup)) File.Move(backup, SelfUpdate.Backup(plan.NewProgram), overwrite: true);
    }

    /// At a portable launcher's start: when its data was somewhere else last time, the paths in builds.json and settings.json that
    /// were in it are put right. Returns where it was (its old data folder), null when it is where it was
    public static string? Follow(LauncherHome home)
    {
        var note = Path.Combine(home.Root, PathName);
        var now = Full(home.Root);
        string? was = null;
        if (File.Exists(note)) was = File.ReadAllText(note).Trim();
        if (string.IsNullOrEmpty(was)) was = null;
        if (was != null && was.Equals(now, StringComparison.Ordinal)) return null;
        if (was != null && !was.Equals(now, Same)) Repath(home, was, now);
        Record(home.Root);   // (last: a start cut short before it does the same again, which changes nothing twice)
        return was == null || was.Equals(now, Same) ? null : was;
    }

    /// Where a copy's original is, for the player to delete once the new place works: beside was (Follow's answer); null: none
    public static string? OldCopyOf(string was)
    {
        if (Directory.Exists(was)) return was;
        var folder = Path.GetDirectoryName(was);
        return !Directory.Exists(folder) ? null
            : Directory.EnumerateDirectories(folder, OldCopy + "*").OrderByDescending(d => d.Length).ThenByDescending(d => d, StringComparer.Ordinal).FirstOrDefault();
    }

    static void Record(string data)
    {
        var note = Path.Combine(data, PathName);
        var text = Full(data);
        if (!File.Exists(note) || File.ReadAllText(note).Trim() != text) AtomicFile.Write(note, text + "\n");
    }

    static void Repath(LauncherHome home, string was, string now)
    {
        var changed = false;
        string? At(string? path)
        {
            if (string.IsNullOrEmpty(path) || !Within(was, path)) return path;
            changed = true;
            return now + path[was.Length..];
        }
        var registry = BuildRegistry.Load(home.Builds);
        foreach (var b in registry.Builds)
        {
            b.Folder = At(b.Folder)!;
            (b.Nup, b.Romfs, b.Exefs) = (At(b.Nup), At(b.Romfs), At(b.Exefs));
        }
        if (changed && registry.Problem == null) registry.Save();

        changed = false;
        var s = LauncherSettings.Load(home.Settings);
        (s.Nup, s.Romfs, s.Exefs, s.Work, s.BuildsFolder) = (At(s.Nup), At(s.Romfs), At(s.Exefs), At(s.Work), At(s.BuildsFolder));
        var seen = new Dictionary<string, long>();
        foreach (var (folder, ticks) in s.SeenCrashLogs) seen[At(folder)!] = ticks;
        s.SeenCrashLogs = seen;
        if (changed) s.Save(home.Settings);
    }

    /// A folder renamed. Windows refuses while anything in it is open, if only for the moment a virus scanner looks: tried for a
    /// few seconds before it counts
    static void Rename(string from, string to)
    {
        for (var n = 0; ; n++)
        {
            try { Directory.Move(from, to); return; }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException && n < 12 && Windows && Directory.Exists(from) && !Path.Exists(to))
            {
                Thread.Sleep(250);
            }
        }
    }

    /// Every file under folder. A link is refused: a copy could neither follow it nor point it anywhere sure
    static IEnumerable<FileInfo> Files(string folder)
    {
        var pending = new Stack<DirectoryInfo>();
        pending.Push(new DirectoryInfo(folder));
        while (pending.Count > 0)
            foreach (var entry in pending.Pop().EnumerateFileSystemInfos())
            {
                // (another start's poke of this launcher, and its hold on the home: InstanceLock's, not the player's)
                if (entry.Name is InstanceLock.LockName or InstanceLock.PokeName) continue;
                if (entry.LinkTarget != null)
                    throw new MoveRefused(Tr.F("{0} is a link, which can't be copied to another drive.", entry.FullName));
                if (entry is DirectoryInfo d) pending.Push(d);
                else yield return (FileInfo)entry;
            }
    }

    static void CopyTree(string from, string to, long total, Action<double>? progress, CancellationToken cancel)
    {
        Directory.CreateDirectory(to);
        foreach (var d in Directory.EnumerateDirectories(from, "*", new EnumerationOptions { RecurseSubdirectories = true, AttributesToSkip = 0 }))
            Directory.CreateDirectory(Path.Combine(to, Path.GetRelativePath(from, d)));
        var buffer = new byte[1 << 20];
        long done = 0;
        foreach (var f in Files(from))
        {
            var dst = Path.Combine(to, Path.GetRelativePath(from, f.FullName));
            using (var r = new FileStream(f.FullName, FileMode.Open, FileAccess.Read, FileShare.Read, 1, FileOptions.SequentialScan))
            using (var w = new FileStream(dst, FileMode.CreateNew, FileAccess.Write, FileShare.None, 1))
            {
                int n;
                while ((n = r.Read(buffer)) > 0)
                {
                    cancel.ThrowIfCancellationRequested();
                    w.Write(buffer, 0, n);
                    done += n;
                    progress?.Invoke(total > 0 ? Math.Min(1, done / (double)total) : 1);
                }
            }
            // (written to while it was read: the copy may be half of each, with the size and the time SameFiles looks for. Windows
            // keeps writers out of a file open here; elsewhere nothing does)
            var (length, time) = (f.Length, f.LastWriteTimeUtc);
            f.Refresh();
            if (f.Length != length || f.LastWriteTimeUtc != time)
                throw new MoveRefused(Tr.T("Some files changed while they were copied. Close timeLink and try again."));
            // (the times too: a build tells by them what it can keep, nx2/make_game.py shader_list_key)
            File.SetLastWriteTimeUtc(dst, f.LastWriteTimeUtc);
            if (!OperatingSystem.IsWindows()) File.SetUnixFileMode(dst, f.UnixFileMode);
        }
    }

    /// Whether the copy has the original's files, by name, size and time (2 seconds apart: a FAT or exFAT drive's own steps)
    static bool SameFiles(string from, string to)
    {
        var left = Files(to).ToDictionary(f => Path.GetRelativePath(to, f.FullName), f => (f.Length, f.LastWriteTimeUtc));
        foreach (var f in Files(from))
        {
            if (!left.Remove(Path.GetRelativePath(from, f.FullName), out var copy)) return false;
            if (copy.Length != f.Length || (copy.LastWriteTimeUtc - f.LastWriteTimeUtc).Duration() > TimeSpan.FromSeconds(2)) return false;
        }
        return left.Count == 0;
    }
}
