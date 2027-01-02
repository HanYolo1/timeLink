using TimeLinkLauncher.Core;

namespace TimeLinkLauncher.ViewModels;

/// The launcher's settings: the channel new builds start on, where builds go, the build files, the update check. Each version
/// keeps its own build settings (step 2)
public sealed class SettingsViewModel : ViewModelBase
{
    readonly LauncherSettings s;
    long? workBytes;
    bool measuring;

    public sealed class ChannelOption(SettingsViewModel owner, string id, string name, string about, string? version) : ViewModelBase
    {
        public string Id => id;
        public string Name => Tr.T(name);
        public string About => Tr.T(about);
        public string Version => version == null ? Tr.T("Not checked yet") : Versions.Shown(version);

        public bool IsPicked
        {
            get => owner.Channel == id;
            set
            {
                if (value) owner.Channel = id;
            }
        }

        public void Changed() => Raise(nameof(IsPicked));
    }

    /// One of the launcher's own channels (where it updates itself from)
    public sealed class LauncherChannelOption(SettingsViewModel owner, string id, string name) : ViewModelBase
    {
        public string Id => id;
        public string Name => Tr.T(name);

        public bool IsPicked
        {
            get => owner.LauncherChannel == id;
            set
            {
                if (value) owner.LauncherChannel = id;
            }
        }

        public void Changed() => Raise(nameof(IsPicked));
    }

    public SettingsViewModel(MainViewModel main)
    {
        Main = main;
        s = main.Service.Settings;
        Channels = ChannelPickerViewModel.All.Select(c => new ChannelOption(this, c.Id, c.Name, c.About, main.Service.NewestOf(c.Id))).ToList();
        LauncherChannels = ChannelPickerViewModel.All.Select(c => new LauncherChannelOption(this, c.Id, c.Name)).ToList();
        DoneCommand = new Command(Done);
        ChangeBuildsCommand = new Command(() => _ = ChangeBuildsAsync());
        ChangeWorkCommand = new Command(() => _ = ChangeWorkAsync());
        DefaultWorkCommand = new Command(() => { s.Work = null; Save(); RaiseAll(nameof(Work)); MeasureWork(); });
        FreeSpaceCommand = new BusyCommand(FreeSpaceAsync, () => workBytes > 0 && !measuring,
                                           e => Main.ShowToast(Tr.F("The build files could not all be deleted: {0}", e.Message)));
        ReleaseNotesCommand = new Command(() => Main.Host?.Open(Releases.Repo + "/releases"));
        AddToMenuCommand = new Command(AddToMenu, () => Program.Layout.File != null);
        RemoveFromMenuCommand = new Command(RemoveFromMenu);
        MoveCommand = new BusyCommand(MoveAsync, () => Main.Home.CanMove && !FreeSpaceCommand.IsBusy, e => Main.ShowToast(e.Message));
        Languages = new[] { new UiLanguageChoice(null, Tr.T("System language")) }
            .Concat(Tr.All.Select(l => new UiLanguageChoice(l.Code, l.Name))).ToList();
        MeasureWork();
    }

    // ---- the launcher's language: the system's until one is picked; a pick changes the window at once ----

    public sealed record UiLanguageChoice(string? Code, string Name)
    {
        public override string ToString() => Name;
    }

    public IReadOnlyList<UiLanguageChoice> Languages { get; }

    public UiLanguageChoice Language
    {
        get => Languages.FirstOrDefault(l => l.Code == s.UiLanguage) ?? Languages[0];
        set
        {
            if (value == null || value.Code == s.UiLanguage) return;
            s.UiLanguage = value.Code;
            Save();
            Tr.Use(s.UiLanguageOr(Controls.SystemLanguage.Name()));
        }
    }

    // ---- the launcher itself: how it is kept, and on Linux its entry in the applications menu ----

    /// Where this launcher is and how (installed, portable), under the launcher's channels
    public string LauncherHint => Tr.Sentences(Tr.T("The channel the launcher updates itself from. Its releases are its own, apart from timeLink's."), Program.Layout.Kind switch
    {
        LauncherKind.Installed => Tr.F("Installed for you in {0}; uninstall it from Apps & features.", ShownPath.Of(Path.GetDirectoryName(Program.Layout.File))),
        LauncherKind.Portable => Tr.F("Portable: everything it keeps is in {0}.", ShownPath.Of(Main.Service.Home.Root)),
        _ => "",
    });

    /// A portable launcher moved to another folder with everything it keeps (HomeMove): the folder picked, then asked (MoveViewModel).
    /// Not while a build's folder is being deleted or the launcher updates itself
    public bool ShowMove => Main.Service.CanMove;
    public BusyCommand MoveCommand { get; }

    async Task MoveAsync(BusyCommand busy, CancellationToken cancel)
    {
        if (Main.Host is not { } host || Program.Layout.File is not { } program) return;
        if (await host.PickFolderAsync(Tr.T("Where to move timeLink"), null) is not { } picked) return;
        // (another drive: everything is measured first)
        Main.Modal = new MoveViewModel(Main, await Task.Run(() => HomeMove.Prepare(program, picked), cancel));
    }

    /// The AppImage's own entry in the applications menu (Linux): added, moved along when the AppImage moved, removed
    public bool ShowMenu => Main.Linux;
    string? MenuTarget => Shortcuts.LauncherInMenu();
    public bool InMenu => MenuTarget != null;
    public string AddToMenuText => MenuTarget == null ? Tr.T("Add to applications menu")
        : MenuTarget != Program.Layout.File ? Tr.T("Point the menu entry here") : Tr.T("Write the menu entry again");
    public string MenuHint => Program.Layout.File == null ? Tr.T("Only the AppImage can be added to the menu.")
        : MenuTarget == null ? Tr.T("Adds timeLink Launcher to your desktop's applications menu, starting this AppImage where it is now.")
        : MenuTarget != Program.Layout.File ? Tr.F("The menu entry starts {0}, not this AppImage.", ShownPath.Of(MenuTarget))
        : Tr.T("timeLink Launcher is in the applications menu. Moved the AppImage? Add it again from its new place.");
    public Command AddToMenuCommand { get; }
    public Command RemoveFromMenuCommand { get; }

    void AddToMenu()
    {
        if (Program.Layout.File is not { } appImage) return;
        try
        {
            using var icon = Avalonia.Platform.AssetLoader.Open(new Uri("avares://TimeLinkLauncher/Assets/timeLink.png"));
            using var bytes = new MemoryStream();
            icon.CopyTo(bytes);
            Shortcuts.AddLauncherToMenu(appImage, bytes.ToArray());
            Main.ShowToast(Tr.T("timeLink Launcher is in the applications menu."));
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { Main.ShowToast(Tr.F("The menu entry could not be written: {0}", e.Message)); }
        RaiseAll(nameof(InMenu), nameof(AddToMenuText), nameof(MenuHint));
    }

    void RemoveFromMenu()
    {
        try
        {
            Shortcuts.RemoveLauncherFromMenu();
            Main.ShowToast(Tr.T("timeLink Launcher is out of the applications menu."));
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { Main.ShowToast(Tr.F("The menu entry could not be removed: {0}", e.Message)); }
        RaiseAll(nameof(InMenu), nameof(AddToMenuText), nameof(MenuHint));
    }

    public MainViewModel Main { get; }
    public IReadOnlyList<ChannelOption> Channels { get; }
    public IReadOnlyList<LauncherChannelOption> LauncherChannels { get; }

    /// The channel the launcher updates itself from; a change is checked at once
    public string LauncherChannel
    {
        get => Main.Service.LauncherChannel;
        set
        {
            if (value == Main.Service.LauncherChannel || !Versions.IsChannel(value)) return;
            s.LauncherChannel = value;
            Save();
            foreach (var c in LauncherChannels) c.Changed();
            // (new builds follow the launcher's channel while none was picked for them)
            foreach (var c in Channels) c.Changed();
            Raise(nameof(ChannelHint));
            _ = Main.Home.CheckReleasesAsync();
        }
    }

    void Save()
    {
        try { Main.Service.SaveSettings(); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { Main.ShowToast(Tr.F("The settings could not be saved: {0}", e.Message)); }
    }

    public string Channel
    {
        get => Main.Service.DefaultChannel;
        set
        {
            if (value == s.DefaultChannel || !Versions.IsChannel(value)) return;
            s.DefaultChannel = value;
            Save();
            foreach (var c in Channels) c.Changed();
            Raise(nameof(ChannelHint));
        }
    }

    public string ChannelHint =>
        Tr.Sentences(ChannelPickerViewModel.AboutOf(Main.Service, Channel, ChannelPickerViewModel.All.FirstOrDefault(c => c.Id == Channel).About ?? ""),
                     Tr.T("Builds you have keep their own channel."));

    public string BuildsFolder
    {
        get => ShownPath.Of(Main.Service.BuildsFolder);
        set
        {
            s.BuildsFolder = string.IsNullOrWhiteSpace(value) ? null : ShownPath.Typed(value.Trim());
            Save();
            Raise();
        }
    }

    public string Work
    {
        get => ShownPath.Of(Main.Service.Work);
        set
        {
            s.Work = string.IsNullOrWhiteSpace(value) ? null : ShownPath.Typed(value.Trim());
            Save();
            Raise();
            MeasureWork();
        }
    }

    public string WorkNote => FreeSpaceCommand.IsBusy ? Tr.T("Deleting the build files…")
        : measuring ? Tr.T("Measuring the build files…")
        : workBytes is long b && b > 0 ? Tr.F("{0} kept to make updates quicker.", Durations.Size(b)) : Tr.T("Nothing kept yet.");

    /// The update check that a change of the launcher's channel starts (HomeViewModel.CheckCommand): a spinner beside the channels
    public BusyCommand CheckCommand => Main.Home.CheckCommand;

    public bool CheckUpdates
    {
        get => s.CheckUpdates;
        set
        {
            s.CheckUpdates = value;
            Save();
            Raise();
        }
    }

    /// The home says when a nightly is out (LauncherSettings.ShowNightlies)
    public bool ShowNightlies
    {
        get => s.ShowNightlies;
        set
        {
            s.ShowNightlies = value;
            Save();
            Raise();
        }
    }

    /// What the Desktop and Start menu shortcuts do: open the launcher, or start the game (LauncherSettings.ShortcutsOpenLauncher,
    /// asked first in the build settings)
    public bool ShortcutsOpenLauncher
    {
        get => s.ShortcutsOpenLauncher == true;
        set
        {
            s.ShortcutsOpenLauncher = value;
            Save();
            Raise();
        }
    }

    /// The game records which of its code runs most while the player plays (LauncherSettings.RecordHotCode)
    public bool RecordHotCode
    {
        get => s.RecordHotCode;
        set
        {
            s.RecordHotCode = value;
            Save();
            Raise();
        }
    }

    /// Builds use that recording (LauncherSettings.UseHotCode)
    public bool UseHotCode
    {
        get => s.UseHotCode;
        set
        {
            s.UseHotCode = value;
            Save();
            Raise();
        }
    }

    public string HotCodeHint => Tr.Sentences(
        HotRecording.Minutes(Main.Service.Home.HotCode) is int m ? Tr.F("{0} min recorded so far.", m) : Tr.T("Nothing recorded yet."),
        Tr.T("Play about 20 minutes in different places, then build the game again. The recording stays on this PC."));

    public string Version => "timeLink Launcher " + (typeof(SettingsViewModel).Assembly.GetName().Version?.ToString(3) ?? "3.0.0");

    public Command DoneCommand { get; }
    public Command ChangeBuildsCommand { get; }
    public Command ChangeWorkCommand { get; }
    public Command DefaultWorkCommand { get; }
    public BusyCommand FreeSpaceCommand { get; }
    public Command ReleaseNotesCommand { get; }

    void MeasureWork()
    {
        var folder = Main.Service.Work;
        measuring = true;
        Raise(nameof(WorkNote));
        FreeSpaceCommand.Changed();
        Task.Run(() =>
        {
            var bytes = Disk.WorkBytes(folder);
            Ui.Post(() =>
            {
                workBytes = bytes;
                measuring = false;
                Raise(nameof(WorkNote));
                FreeSpaceCommand.Changed();
                MoveCommand.Changed();
            });
        });
    }

    /// The build files deleted: the next build or update makes them again. Only what make_game made there (Disk.WorkParts): the
    /// folder may be one the player chose, holding other things. Gigabytes: off the window's thread, the link off meanwhile
    async Task FreeSpaceAsync(BusyCommand busy, CancellationToken cancel)
    {
        var folder = Main.Service.Work;
        var freed = workBytes ?? 0;
        Raise(nameof(WorkNote));
        try
        {
            await Task.Run(() => Disk.FreeWork(folder));
            Main.ShowToast(Tr.F("Freed {0} of build files. The next update makes them again.", Durations.Size(freed)));
        }
        finally
        {
            MeasureWork();
        }
    }

    async Task ChangeBuildsAsync()
    {
        if (Main.Host is not { } host) return;
        if (await host.PickFolderAsync(Tr.T("Where builds go"), Main.Service.BuildsFolder) is { } picked) BuildsFolder = Path.GetFullPath(picked);
    }

    async Task ChangeWorkAsync()
    {
        if (Main.Host is not { } host) return;
        if (await host.PickFolderAsync(Tr.T("Where the build files go"), Main.Service.Work) is { } picked) Work = Path.GetFullPath(picked);
    }

    void Done()
    {
        Save();
        Main.ShowHome();
    }
}

/// Moving a portable launcher (LauncherService.MoveAsync): where it goes and what goes along, asked before; then the copy's
/// progress when it goes to another drive. It ends with this launcher closed and the one in the new folder open
public sealed class MoveViewModel : ViewModelBase
{
    readonly HomeMove.Plan plan;

    public MoveViewModel(MainViewModel main, HomeMove.Plan plan)
    {
        Main = main;
        this.plan = plan;
        MoveCommand = new BusyCommand(MoveAsync, null, e => { problem = Tr.F("timeLink was not moved: {0}", e.Message); RaiseAll(nameof(Problem), nameof(HasProblem)); });
        MoveCommand.PropertyChanged += (_, _) => { RaiseAll(nameof(CanLeave)); CancelCommand?.Changed(); };
        CancelCommand = new Command(() => { if (MoveCommand.IsBusy) MoveCommand.Cancel(); else Main.Modal = null; }, () => CanLeave);
    }

    string? problem;

    public MainViewModel Main { get; }
    public string To => ShownPath.Of(plan.To);
    public bool Copies => plan.Copies;
    public string CopyNote => Tr.F("This is another drive, so {0} is copied. That can take a while. The old copy stays until you delete it.", Durations.Size(plan.Bytes ?? 0));
    public string? Problem => problem;
    public bool HasProblem => problem != null;
    /// Cancel closes the dialog, or stops a copy
    public bool CanLeave => !MoveCommand.IsBusy || MoveCommand.CanCancel;
    public BusyCommand MoveCommand { get; }
    public Command CancelCommand { get; }

    async Task MoveAsync(BusyCommand busy, CancellationToken cancel)
    {
        problem = null;
        RaiseAll(nameof(Problem), nameof(HasProblem));
        var shown = -1;
        await Task.Run(() => Main.Service.MoveAsync(plan,
            p =>
            {
                // (once for each percent, not for each megabyte of tens of GB)
                var now = (int)(p * 100);
                if (Interlocked.Exchange(ref shown, now) != now) Ui.Post(() => busy.Report(Tr.F("Copying… {0}%", now), p, canCancel: true));
            },
            text => Ui.Post(() => busy.Report(text, canCancel: false)), cancel), CancellationToken.None);
        Moved = true;
        Main.Host?.Close();
    }

    /// The new launcher runs: this window may close
    public bool Moved { get; private set; }
}
