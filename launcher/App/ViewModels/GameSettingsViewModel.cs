using Avalonia.Threading;
using TimeLinkLauncher.Core;

namespace TimeLinkLauncher.ViewModels;

/// One setting's choice, in the launcher's language
public sealed record GameChoiceItem(GameChoice Choice, string Text);

/// One row of the page: a switch, a list or a slider
public sealed class GameSettingViewModel(GameSettingsViewModel page, GameSetting setting) : ViewModelBase
{
    IReadOnlyList<GameChoice> offered = Array.Empty<GameChoice>();
    bool shown;

    public GameSetting Setting => setting;
    public string Name => Tr.T(setting.Name);
    public bool IsSwitch => setting.IsSwitch;
    public bool IsList => !setting.IsSwitch && !setting.IsNumber;
    public bool IsNumber => setting.IsNumber;
    public double Min => setting.Min;
    public double Max => setting.Max;
    public double Step => setting.Step;
    public bool IsShown { get => shown; private set => Set(ref shown, value); }
    public IReadOnlyList<GameChoiceItem> Choices { get; private set; } = Array.Empty<GameChoiceItem>();

    int Value => GameSettings.Value(page.File, setting);

    /// What the setting is, then what the choice does
    public string Help
    {
        get
        {
            var note = setting.Choices.FirstOrDefault(c => c.Value == Value)?.Note;
            var missing = GameSettings.MissingNote(page.File, setting, page.Pc);
            return Tr.Sentences(setting.Help.Length > 0 ? Tr.T(setting.Help) : "", note != null ? Tr.T(note) : "", missing != null ? Tr.T(missing) : "");
        }
    }

    public bool On
    {
        get => IsSwitch && Value != 0;
        set { if (IsSwitch && value != On) page.Change(setting, value ? 1 : 0); }
    }

    public GameChoiceItem? Picked
    {
        get => IsList ? Choices.FirstOrDefault(c => c.Choice.Value == Value) : null;
        // (null: the list was replaced, no choice of the player's)
        set { if (IsList && value != null && value.Choice.Value != Value) page.Change(setting, value.Choice.Value); }
    }

    public double Number
    {
        get => IsNumber ? Value : 0;
        set
        {
            if (!IsNumber) return;
            var v = Math.Clamp(setting.Min + (int)Math.Round((value - setting.Min) / setting.Step) * setting.Step, setting.Min, setting.Max);
            if (v != Value) page.Change(setting, v);
        }
    }

    public string NumberText => IsNumber ? GameSettings.NumberText(setting, Value) : "";

    /// The row as the file and this PC have it now
    public void Refresh()
    {
        IsShown = GameSettings.Shown(page.File, setting, page.Pc);
        if (!IsShown) return;
        if (IsList)
        {
            var now = GameSettings.ChoicesOf(page.File, setting, page.Pc);
            if (!now.SequenceEqual(offered))
            {
                offered = now;
                Choices = now.Select(c => new GameChoiceItem(c, Tr.T(c.Text))).ToList();
                Raise(nameof(Choices));
            }
        }
        RaiseAll(nameof(Help), nameof(On), nameof(Picked), nameof(Number), nameof(NumberText));
    }
}

/// A heading and its rows
public sealed class GameSettingsSection(string title, IReadOnlyList<GameSettingViewModel> rows) : ViewModelBase
{
    public string Title => title.Length > 0 ? Tr.T(title) : "";
    public bool HasTitle => title.Length > 0;
    public IReadOnlyList<GameSettingViewModel> Rows => rows;
    public bool IsShown => rows.Any(r => r.IsShown);

    public void Refresh()
    {
        foreach (var r in rows) r.Refresh();
        Raise(nameof(IsShown));
    }
}

public sealed class GameSettingsTabItem(GameSettingsViewModel page, GameSettingsTab id, string name) : ViewModelBase
{
    public GameSettingsTab Id => id;
    public string Name => Tr.T(name);
    public bool IsPicked { get => page.Tab == id; set { if (value) page.Tab = id; } }
    public void Changed() => Raise(nameof(IsPicked));
}

/// A version in the page's list, named as the home names it
public sealed record GameSettingsTarget(BuildEntry Entry)
{
    public string Name => Entry.Version is { } v ? Versions.Shown(v) : Entry.Name;
}

/// The game's settings (Core/GameSettings.cs), changed while it is closed: one version's at a time, each change written shortly after
/// it is made. While the game runs the page only says so, since the game writes the file from its own copy
public sealed class GameSettingsViewModel : ViewModelBase
{
    readonly DispatcherTimer write, watch;
    readonly Dictionary<string, string?> unsaved = new(StringComparer.Ordinal);
    readonly IReadOnlyDictionary<GameSettingsTab, IReadOnlyList<GameSettingsSection>> sections;
    Dictionary<string, string> file = new(StringComparer.Ordinal);
    GameSettingsTarget? target;
    string path = "";
    GameSettingsTab tab;
    bool running, loaded, usable = true, looking;

    public GameSettingsViewModel(MainViewModel main)
    {
        Main = main;
        DoneCommand = new Command(() => { Flush(); Main.ShowHome(); });
        Targets = main.Service.Registry.Builds.Where(main.Service.IsBuilt).Select(b => new GameSettingsTarget(b)).ToList();
        Tabs = new[]
        {
            new GameSettingsTabItem(this, GameSettingsTab.Graphics, Tr.N("Graphics")), new GameSettingsTabItem(this, GameSettingsTab.Audio, Tr.N("Audio")),
            new GameSettingsTabItem(this, GameSettingsTab.Gameplay, Tr.N("Gameplay")), new GameSettingsTabItem(this, GameSettingsTab.Controls, Tr.N("Controls")),
        };
        sections = GameSettings.All.GroupBy(s => s.Tab).ToDictionary(t => t.Key, t => (IReadOnlyList<GameSettingsSection>)t.GroupBy(s => s.Section)
            .Select(g => new GameSettingsSection(g.Key, g.Select(s => new GameSettingViewModel(this, s)).ToList())).ToList());
        // (a slider's drag is many changes: written once it rests)
        write = new DispatcherTimer(TimeSpan.FromMilliseconds(300), DispatcherPriority.Background, (_, _) => Flush());
        write.Stop();
        watch = new DispatcherTimer(TimeSpan.FromSeconds(2), DispatcherPriority.Background, (_, _) => _ = LookAsync());
        running = GameRuns();
        target = Targets.FirstOrDefault(b => b.Entry.Default) ?? Targets.FirstOrDefault();
        Load();
        watch.Start();
    }

    public MainViewModel Main { get; }
    public Command DoneCommand { get; }
    public IReadOnlyList<GameSettingsTarget> Targets { get; }
    public bool SeveralTargets => Targets.Count > 1;
    public IReadOnlyList<GameSettingsTabItem> Tabs { get; }
    public IReadOnlyList<GameSettingsSection> Sections => sections[tab];
    public IReadOnlyDictionary<string, string> File => file;
    public GameSettingsPc Pc { get; private set; } = new();

    public GameSettingsTarget? Target
    {
        get => target;
        set
        {
            if (value == null || value == target) return;
            Flush();
            target = value;
            Raise();
            Load();
        }
    }

    public GameSettingsTab Tab
    {
        get => tab;
        set
        {
            if (!Set(ref tab, value)) return;
            foreach (var t in Tabs) t.Changed();
            Raise(nameof(Sections));
        }
    }

    public bool CanChange => loaded && !running;
    public bool ShowRows => loaded;
    public bool HasNotice => running || !loaded;
    public string Notice => running
        ? Tr.T("timeLink is running. Close it to change its settings here, or press F1 in the game for its own menu.")
        : !usable ? Tr.F("The settings file cannot be changed here: {0}", ShownPath.Of(path))
        : target == null ? Tr.T("not built: its game is missing")
        : Tr.T("Start this version once first: the game then chooses settings for this PC, and they can be changed here.");

    bool GameRuns()
    {
        try { return Saves.Running(Main.Service.Platform).Contains(Saves.timeLink.Display); }
        catch (Exception e) when (e is InvalidOperationException or System.ComponentModel.Win32Exception or UnauthorizedAccessException) { return false; }
    }

    /// The game started or closed meanwhile: its settings as it left them. Ends once the page is left
    async Task LookAsync()
    {
        if (Main.Page != this)
        {
            watch.Stop();
            return;
        }
        if (looking) return;
        looking = true;
        var now = await Task.Run(GameRuns);
        looking = false;
        if (now == running || Main.Page != this) return;
        running = now;
        unsaved.Clear();
        write.Stop();
        Load();
    }

    /// The version's file read again. One with no settings of its own yet takes the other versions' first, as Play does
    void Load()
    {
        loaded = false;
        usable = true;
        file = new Dictionary<string, string>(StringComparer.Ordinal);
        if (target?.Entry is { } b)
        {
            path = Main.Service.OptionsFileOf(b.Folder);
            var found = GameSettings.Load(path, out usable);
            if (found == null && usable && !running && Main.Service.CarrySettings(b.Folder) != null) found = GameSettings.Load(path, out usable);
            if (found != null) (file, loaded) = (found, true);
            var (w, h) = Main.Host?.ScreenSize() ?? (0, 0);
            Pc = new GameSettingsPc(b.Dlss == true || GameFolder.HasDlss(b.Folder), b.Fsr, Main.Service.Gpus, w, h,
                                    Versions.TrackOf(b.Version) == Versions.Nightly || Versions.Newer(b.Version, "v0.5.0"));
        }
        Refresh();
    }

    void Refresh()
    {
        foreach (var s in sections.Values.SelectMany(s => s)) s.Refresh();
        RaiseAll(nameof(CanChange), nameof(ShowRows), nameof(HasNotice), nameof(Notice));
    }

    /// A row changed by the player, shown at once with the rows that follow it
    public void Change(GameSetting setting, int value)
    {
        if (!CanChange) return;
        foreach (var (key, text) in GameSettings.Change(file, setting, value))
        {
            unsaved[key] = text;
            if (text == null) file.Remove(key);
            else file[key] = text;
        }
        Refresh();
        write.Stop();
        write.Start();
    }

    /// What was changed written to the file now
    public void Flush()
    {
        write.Stop();
        if (unsaved.Count == 0) return;
        var edits = new Dictionary<string, string?>(unsaved, StringComparer.Ordinal);
        unsaved.Clear();
        try
        {
            if (GameSettings.Save(path, edits, GameRuns)) return;
            running = GameRuns();   // (not written: the page now says why)
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            Main.ShowToast(Tr.F("The settings could not be saved: {0}", e.Message));
        }
        Load();
    }
}
