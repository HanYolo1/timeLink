using System.Text.Json;

namespace TimeLinkLauncher.Core;

/// What the earlier builds on this PC took, from make_game.py's record in the build files folder (build_times.json, record_times:
/// the last 20 builds' stages, and each compiled file's seconds). Empty when there is none to use: the forecast is then
/// BuildForecast's reference PC, scaled
public sealed class BuildHistory
{
    /// One build: how many files it compiled of how many, and its stages' seconds (null: the record does not say).
    /// Lifted: it translated the game, not kept an earlier build's translation
    public sealed record Build(int Compiled, int Modules, double Compile, double? Read, double? Lift, double? Finish, bool Lifted, bool Update)
    {
        /// Every file or nearly: a first build, or a version that changed what all of them include
        public bool Full => Modules > 0 && Compiled >= 0.9 * Modules;
        /// Some of them: an update's compile
        public bool Partial => Compiled > 0 && !Full;
    }

    public static readonly BuildHistory None = new(Array.Empty<Build>(), 0, 0);

    /// Oldest first
    public IReadOnlyList<Build> Builds { get; }
    /// The files this PC has compiled, and one compile's seconds of each added up
    public int Files { get; }
    public double FileSeconds { get; }

    BuildHistory(IReadOnlyList<Build> builds, int files, double fileSeconds)
    {
        Builds = builds;
        Files = files;
        FileSeconds = fileSeconds;
    }

    public static BuildHistory Load(string work)
    {
        try { return Parse(File.ReadAllText(Path.Combine(work, "build_times.json"))); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException or NotSupportedException) { return None; }
    }

    static double? Number(JsonElement e, string name) =>
        e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Number && v.TryGetDouble(out var d) && double.IsFinite(d) && d >= 0 ? d : null;

    public static BuildHistory Parse(string json)
    {
        try
        {
            using var doc = JsonDocument.Parse(json);
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object || Number(root, "format") != 1) return None;
            var builds = new List<Build>();
            if (root.TryGetProperty("builds", out var list) && list.ValueKind == JsonValueKind.Array)
                foreach (var b in list.EnumerateArray())
                {
                    if (b.ValueKind != JsonValueKind.Object || Number(b, "compile_seconds") is not double compile) continue;
                    var phases = b.TryGetProperty("phases", out var ph) && ph.ValueKind == JsonValueKind.Object ? ph : default;
                    double? Phase(string id) => phases.ValueKind == JsonValueKind.Object ? Number(phases, id) : null;
                    // (the lift's own steps are in the record only when it ran)
                    var lifted = phases.ValueKind == JsonValueKind.Object
                                 && phases.EnumerateObject().Any(x => x.Name.StartsWith("lift: ", StringComparison.Ordinal));
                    builds.Add(new Build((int)Math.Min(Number(b, "compiled") ?? 0, 1e6), (int)Math.Min(Number(b, "modules") ?? 0, 1e6), compile,
                                         Phase("read"), Phase("lift"), Phase("finish"), lifted,
                                         b.TryGetProperty("kind", out var kind) && kind.ValueKind == JsonValueKind.String && kind.GetString() == "update"));
                }
            var files = 0;
            double sum = 0;
            if (root.TryGetProperty("seconds", out var seconds) && seconds.ValueKind == JsonValueKind.Object)
                foreach (var f in seconds.EnumerateObject())
                    if (Number(seconds, f.Name) is double s)
                    {
                        files++;
                        sum += s;
                    }
            return new BuildHistory(builds, files, sum);
        }
        catch (JsonException) { return None; }
    }
}

/// What this build starts from, as the launcher can see before it runs. What it cannot see, how many files a new version changes,
/// make_game says once the game is translated (@@plan, @@eta)
/// ReadBefore: the folder holds these game files already; SameVersion: the last build made was this version;
/// Translation, Objects: the last build's are in the build files folder (Free up space lets them go)
public sealed record BuildStart(bool ReadBefore = false, bool SameVersion = false, bool Translation = false, bool Objects = false)
{
    public static BuildStart Look(BuildSource source, string folder, string work, bool sameVersion)
    {
        try
        {
            return new BuildStart(Read(source, folder), sameVersion, File.Exists(Path.Combine(work, "sa", "gen", ".lift_key")),
                                  Directory.Exists(Path.Combine(work, "objcache")) && Directory.EnumerateFiles(Path.Combine(work, "objcache"), "*.o").Any());
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException) { return new BuildStart(); }
    }

    /// make_game.py's own test (its stamp in the folder: the .nup's name and size)
    static bool Read(BuildSource source, string folder)
    {
        if (source is BuildSource.Update) return true;
        if (source is not BuildSource.Nup nup) return false;
        var stamp = Path.Combine(folder, ".timeLink_romfs");
        return File.Exists(stamp) && File.Exists(nup.Path) && Directory.Exists(Path.Combine(folder, "romfs")) && Directory.Exists(Path.Combine(folder, ".timeLink_exefs"))
               && File.ReadAllText(stamp).Trim() == $"unpacked by this builder: {Path.GetFileName(nup.Path)} {new FileInfo(nup.Path).Length}";
    }
}

/// One build's forecast, by stage: what this PC took before where its record says, else BuildForecast's reference PC scaled by the
/// threads; and what the build keeps of the last one taken off
public sealed class StageForecast
{
    // (a stage that keeps the last build's work still copies the game's code, checks every file's key and links: seconds)
    const double KeptSeconds = 5, NothingChanged = 15;
    // (shorter than any read of a dump: the record does not say that a read was skipped)
    const double ReadSkipped = 15;
    const int Recent = 3;

    readonly int threads;
    readonly Dictionary<string, double> full = new(), expected = new();

    /// The reference PC's alone, every stage in full
    public StageForecast(int threads) : this(threads, BuildHistory.None, new BuildStart()) { }

    /// threads: this build's CPU threads; thenThreads: the last builds' (null: the same); shaders: what preparing the shaders took
    /// the last times, newest first
    public StageForecast(int threads, BuildHistory history, BuildStart start, int? thenThreads = null, IEnumerable<double>? shaders = null)
    {
        this.threads = threads;
        var scale = BuildForecast.ThreadScale(threads, thenThreads is int t and > 0 ? t : threads);
        var builds = history.Builds.Reverse().ToList();

        void Know(string id, double? seconds)
        {
            if (seconds is double s and > 0) full[id] = s;
        }
        Know("read", Typical(builds.Where(b => !b.Update && b.Read > ReadSkipped).Select(b => b.Read!.Value)));
        Know("lift", Typical(builds.Where(b => b.Lifted && b.Lift > 0).Select(b => b.Lift!.Value)) * scale);
        Know("finish", Typical(builds.Where(b => b.Finish > 0).Select(b => b.Finish!.Value)));
        Know(MakeGameProtocol.ShadersStage, Typical(shaders ?? Array.Empty<double>()) * scale);
        // (every file: the last time it was done, else each file's own time shared out over the compilers)
        if (builds.FirstOrDefault(b => b.Full) is { } whole) Know("compile", whole.Compile * scale);
        else if (builds.Count > 0 && builds[0].Modules > 0 && history.Files >= 0.9 * builds[0].Modules)
            Know("compile", history.FileSeconds / Math.Max(1, threads));

        if (start.ReadBefore) expected["read"] = KeptSeconds;
        if (start.SameVersion && start.Translation) expected["lift"] = KeptSeconds;
        if (start.Objects)
        {
            var compile = start.SameVersion
                ? Typical(builds.Where(b => b.Compiled == 0 && b.Modules > 0).Select(b => b.Compile)) ?? NothingChanged
                : Typical(builds.Where(b => b.Partial).Select(b => b.Compile)) * scale;   // (what an update usually compiles here)
            if (compile is double c) expected["compile"] = Math.Min(c, Full("compile"));
        }
    }

    /// The middle of the last few: one build beside a busy PC does not move it
    static double? Typical(IEnumerable<double> newestFirst)
    {
        var last = newestFirst.Take(Recent).Order().ToList();
        return last.Count == 0 ? null : (last[(last.Count - 1) / 2] + last[last.Count / 2]) / 2;
    }

    /// The stage with nothing kept: what a finished stage is measured against for the pace
    public double Full(string stage) => full.TryGetValue(stage, out var s) ? s : BuildForecast.Seconds(stage, threads);

    /// The stage in this build
    public double Seconds(string stage) => expected.TryGetValue(stage, out var s) ? s : Full(stage);

    /// Whether the stage is expected to keep what an earlier build did
    public bool Keeps(string stage) => expected.ContainsKey(stage);

    /// The whole build: download, the tools' download first; shaders, the shaders prepared now
    public double Total(bool download, bool shaders) => BuildForecast.Stages(download, shaders).Sum(Seconds);
}
