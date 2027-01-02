using System.Globalization;

namespace TimeLinkLauncher.Core;

public enum GameSettingsTab { Graphics, Audio, Gameplay, Controls }

/// One value of a setting: its number in timeLink_options.ini, its name and what it does (English, for Tr.T). Offered: false for
/// one that is only shown when the file already has it
public sealed record GameChoice(int Value, string Text, string? Note = null, bool Offered = true);

/// A row of the game's Insert menu (gpu/vk/vk_menu.cpp rows) that the launcher can change too. Choices: a list to pick from; none:
/// a number from Min to Max by Step. Custom: changing it makes the Quality preset Custom, as in the menu (its preset_exempt)
public sealed record GameSetting(string Key, GameSettingsTab Tab, string Section, string Name, string Help)
{
    public IReadOnlyList<GameChoice> Choices { get; init; } = Array.Empty<GameChoice>();
    public int Min { get; init; }
    public int Max { get; init; }
    public int Step { get; init; }
    public string Format { get; init; } = "{0}%";
    public bool Custom { get; init; }
    public bool IsNumber => Choices.Count == 0;
    public bool IsSwitch => Choices.Count == 2 && Choices[0].Text == "Off" && Choices[1].Text == "On";
}

/// What decides which choices are offered: whether the build has DLSS and FSR 4 (null: not known), the makers of this PC's graphics
/// cards (none: not known), the screen's size (0 x 0: not known) and whether the version makes frames with FSR 3.1
public sealed record GameSettingsPc(bool? Dlss = null, bool? Fsr4 = null, IReadOnlyList<string>? Gpus = null, int ScreenWidth = 0, int ScreenHeight = 0,
                                    bool Fsr3Fg = true)
{
    /// Whether DLSS may run here: not in a build without it, nor on a PC known to have no NVIDIA card
    public bool MayRunDlss => Dlss != false && (Gpus is not { Count: > 0 } gpus || gpus.Contains(SystemInfo.Nvidia));
}

/// The game's own settings, timeLink_options.ini, changed while the game is closed. The rows, their names, numbers and steps are the
/// Insert menu's, and tests/test_launcher_game_settings.py compares them. A row shows only when the build's file has its line: the
/// game writes every row it has, so a version without a setting never shows it. The game reads the file at its start and writes it
/// whole while it runs, so nothing is written here meanwhile
public static class GameSettings
{
    static readonly GameChoice[] OffOn = { new(0, Tr.N("Off")), new(1, Tr.N("On")) };
    static readonly string Resolution = Tr.N("Resolution and upscaling"), Frames = Tr.N("Frame generation and latency"),
                           Screen = Tr.N("Screen"), Hdr = "HDR", Detail = Tr.N("Detail"), Memory = Tr.N("GPU and memory"), Motion = Tr.N("Motion");

    public const int Native = -1;     // (the Render resolution's Native: saved as the Upscaler's DLAA or FSR 4 Native AA)
    public const int OwnShape = 2;    // (the Aspect ratio while the Output resolution has a shape of its own)
    const int AutoPreset = 6;

    static GameSetting Row(string key, GameSettingsTab tab, string section, string name, string help, GameChoice[] choices, bool custom = false) =>
        new(key, tab, section, name, help) { Choices = choices, Custom = custom };
    static GameSetting Number(string key, GameSettingsTab tab, string section, string name, string help, int min, int max, int step,
                              string format = "{0}%", bool custom = false) =>
        new(key, tab, section, name, help) { Min = min, Max = max, Step = step, Format = format, Custom = custom };

    public static IReadOnlyList<GameSetting> All { get; } = new[]
    {
        Row("quality_preset", GameSettingsTab.Graphics, "", Tr.N("Quality preset"),
            Tr.N("Sets the scaling rows and memory limits for a GPU with that much memory. The Upscaler and Frame generation stay yours."),
            new GameChoice[]
            {
                new(0, Tr.N("Custom")), new(6, Tr.N("Auto (this PC)"), Tr.N("The game chooses for this PC when it next starts.")),
                new(1, Tr.N("Minimum (4GB)")), new(2, Tr.N("Low (6GB)")), new(3, Tr.N("Balanced (8GB)")), new(4, Tr.N("High (12GB)")),
                new(5, Tr.N("Ultra (16GB+)")),
            }),
        Row("ultrawide", GameSettingsTab.Graphics, Resolution, Tr.N("Aspect ratio"), "",
            new GameChoice[]
            {
                new(1, Tr.N("Monitor's shape"), Tr.N("Your monitor's own shape: the picture fills it. The HUD keeps its 16:9 shape in the middle.")),
                new(0, "16:9", Tr.N("The game's own shape.")),
                new(OwnShape, Tr.N("The Output resolution's"), Offered: false),
            }),
        Row("output_res", GameSettingsTab.Graphics, Resolution, Tr.N("Output resolution"),
            Tr.N("The game's whole frame, HUD included, before it is scaled to the window. Docked only."), new GameChoice[] { new(0, "") }),
        Row("handheld_profile", GameSettingsTab.Graphics, Resolution, Tr.N("Profile"), Tr.N("Runs the game as the console docked or handheld."),
            new GameChoice[]
            {
                new(0, Tr.N("Docked")),
                new(1, Tr.N("Handheld"), Tr.N("As in the hands: the game at the console's handheld size (1536x864), lighter on the GPU.")),
            }, custom: true),
        Row("dlss", GameSettingsTab.Graphics, Resolution, Tr.N("Upscaler"), Tr.N("What scales the 3D up to the Output resolution."),
            new GameChoice[]
            {
                new(0, Tr.N("Game's own")),
                new(1, "NVIDIA DLSS", Tr.N("DLSS and DLAA: need an NVIDIA RTX GPU.")),
                new(3, "AMD FSR 3.1"), new(4, "AMD FSR 4"), new(6, Tr.N("Off (no upscaling)")),
            }, custom: true),
        Row("dlss_model", GameSettingsTab.Graphics, Resolution, Tr.N("DLSS model"), Tr.N("Which of NVIDIA's DLSS networks draws the picture."),
            new GameChoice[] { new(0, "Transformer (K)"), new(1, "Transformer 2 (M)"), new(2, "Transformer 2 (L)"), new(3, Tr.N("NVIDIA default")) }),
        Row("resolution", GameSettingsTab.Graphics, Resolution, Tr.N("Render resolution"),
            Tr.N("The share of the output the 3D is drawn at; the Upscaler fills in the rest."), new GameChoice[] { new(0, Tr.N("Auto (dynamic)")) }, custom: true),
        Number("sharpness", GameSettingsTab.Graphics, Resolution, Tr.N("Sharpness"),
               Tr.N("Sharpens the picture as it goes to the window, with any filter. Too much shows halos around edges."), 0, 100, 10, custom: true),

        Row("frame_generation", GameSettingsTab.Graphics, Frames, Tr.N("Frame generation"),
            Tr.N("Makes frames between the game's own, for smoother motion, at a little input delay. Fast motion or camera cuts can show artifacts."),
            new GameChoice[]
            {
                new(0, Tr.N("Off")), new(1, Tr.N("Auto"), Tr.N("With DLSS FG, one made frame between each two of the game's where the display has room for it. Otherwise a frame for each of the display's refreshes, none made when the game keeps up.")),
                new(2, "2x"), new(3, "3x"), new(4, "4x"), new(5, "5x"), new(6, "6x"), new(7, "7x"), new(8, "8x"),
            }),
        Row("frame_generation_by", GameSettingsTab.Graphics, Frames, Tr.N("Frame generation by"),
            Tr.N("Who makes the frames. NVIDIA DLSS Frame Generation needs a temporal Upscaler (DLSS, DLAA or FSR) for the scene's depth and motion."),
            new GameChoice[] { new(0, "DLSS FG"), new(1, Tr.N("Built-in FG")), new(2, "FSR 3.1 FG") }),
        Row("frame_pacing", GameSettingsTab.Graphics, Frames, Tr.N("Frame pacing"), Tr.N("When each frame is shown."),
            new GameChoice[]
            {
                new(0, Tr.N("Off"), Tr.N("As soon as it is ready.")),
                new(1, Tr.N("On"), Tr.N("At an even interval: less stutter, at up to one frame of delay.")),
            }, custom: true),
        Row("frame_rate_cap", GameSettingsTab.Graphics, Frames, Tr.N("Game frame rate cap"),
            Tr.N("Limits frames rendered by the game. Generated frames are additional. Past 60 is experimental: the game keeps real time, but some cutscenes and bosses can misbehave (Gohma, the intro's narration). 60 is the safe choice."),
            new GameChoice[] { new(0, Tr.N("60 (the console's)")), new(1, "90"), new(2, "120"), new(3, "144"), new(4, "165"), new(5, "240"), new(6, Tr.N("Uncapped")) }),
        Row("nvidia_reflex", GameSettingsTab.Graphics, Frames, "NVIDIA Reflex",
            Tr.N("NVIDIA GPUs: each frame starts as late as it can, for less input delay. With frame generation too: it paces the game's frames."),
            new GameChoice[] { new(0, Tr.N("Off")), new(1, Tr.N("On")), new(2, Tr.N("On + Boost")) }),
        Row("amd_anti-lag_2", GameSettingsTab.Graphics, Frames, "AMD Anti-Lag 2",
            Tr.N("AMD GPUs: each frame starts as late as it can, for less input delay. With frame generation too: it paces the game's frames."), OffOn),

        Row("fullscreen", GameSettingsTab.Graphics, Screen, Tr.N("Fullscreen"),
            Tr.N("Fills the whole screen with the game, without the window's border. The same as F11."), OffOn),
        Row("vsync", GameSettingsTab.Graphics, Screen, "V-Sync", "",
            new GameChoice[]
            {
                new(0, Tr.N("Auto"), Tr.N("No tearing and no wait where the driver allows it (mailbox); otherwise as On, or on Windows as Off.")),
                new(1, Tr.N("On"), Tr.N("Each frame waits for the display's refresh: no tearing, at most the display's rate.")),
                new(2, Tr.N("Off"), Tr.N("Each frame is shown at once: the least delay, and it can tear. Where the driver cannot, as Auto.")),
            }),
        Row("upscaling", GameSettingsTab.Graphics, Screen, Tr.N("Window scaling filter"),
            Tr.N("How the finished picture is scaled to the window, when its size differs from the Output resolution."),
            new GameChoice[] { new(0, Tr.N("Off")), new(1, "Catmull-Rom"), new(2, "Lanczos") }, custom: true),
        Row("ultrawide_menus", GameSettingsTab.Graphics, Screen, Tr.N("Ultrawide menus"),
            Tr.N("With the Aspect ratio at the monitor's shape: the pause, item and map menus, and what shows beside them. Loading screens and pre-rendered movies, which draw no world either, get the same sides."),
            new GameChoice[] { new(0, Tr.N("Full width")), new(1, Tr.N("Centred, blurred sides")), new(2, Tr.N("Centred, black bars")) }),

        Row("hdr", GameSettingsTab.Graphics, Hdr, "HDR",
            Tr.N("HDR10 out on an HDR display (Windows: Use HDR on in the display settings). Expanded: the game's SDR picture, its white at the paper white and its highlights up to the peak. Native: the game's own HDR, told the display's peak and paper white."),
            new GameChoice[] { new(0, Tr.N("Off")), new(1, Tr.N("Expanded")), new(2, Tr.N("Native (the game's)")) }),
        Number("hdr_paper_white", GameSettingsTab.Graphics, Hdr, Tr.N("HDR paper white"),
               Tr.N("How bright the picture's white is with HDR on. Around 200 for a normal room; higher in a bright one."), 80, 400, 10, "{0} nits"),
        Number("hdr_peak_brightness", GameSettingsTab.Graphics, Hdr, Tr.N("HDR peak brightness"),
               Tr.N("The brightest highlights with HDR on: set it to your display's peak brightness."), 400, 4000, 100, "{0} nits"),
        Number("hdr_contrast", GameSettingsTab.Graphics, Hdr, Tr.N("HDR contrast"),
               Tr.N("The HDR picture's contrast around mid grey, as the RenoDX HDR mods grade it: above 100% deeper shadows and brighter highlights, which ease into the peak brightness; below it flatter. With Native the game's own HDR picture is graded too, under the peak brightness the game is told."),
               50, 200, 5),
        Row("hdr_tone_mapper", GameSettingsTab.Graphics, Hdr, Tr.N("HDR tone mapper"),
            Tr.N("With Native, how the game's scene meets the peak brightness. Vanilla: the game's own curve. PsychoV35: RenoDX's tone mapper, the same mid grey with highlights that roll off into the peak and keep their colour."),
            new GameChoice[] { new(0, "Vanilla"), new(1, "PsychoV35") }),

        Row("anisotropic_filtering", GameSettingsTab.Graphics, Detail, Tr.N("Anisotropic filtering"),
            Tr.N("Keeps textures sharp on surfaces seen at a slant, such as the ground ahead: higher is sharper in the distance, for a little GPU time. Game's is the console's own (1x or 2x)."),
            new GameChoice[] { new(0, Tr.N("Game's")), new(1, "2x"), new(2, "4x"), new(3, "8x"), new(4, "16x") }),
        Row("threaded_rendering", GameSettingsTab.Graphics, Memory, Tr.N("Threaded rendering"),
            Tr.N("Draws the picture on threads of its own, beside the game's, on a processor with threads to spare."),
            new GameChoice[] { new(0, Tr.N("Auto")), new(1, Tr.N("On")), new(2, Tr.N("Off")) }),
        Row("vram_budget", GameSettingsTab.Graphics, Memory, Tr.N("VRAM budget"),
            Tr.N("How much video memory the game's textures may use, and its copies of game memory with them. Lower it if the game stutters after a while of play; a preset sets it."),
            new GameChoice[]
            {
                new(0, Tr.N("Auto")), new(1, "2.2 GB", Offered: false), new(2, "3.6 GB"), new(3, "4.8 GB"), new(4, "6 GB"), new(5, "7.5 GB"),
                new(6, "9 GB"), new(7, "11 GB"),
            }),

        Number("volume", GameSettingsTab.Audio, "", Tr.N("Volume"),
               Tr.N("How loud the game plays. The game's own sound settings and Windows' volume still apply."), 0, 100, 5),
        Row("mute_in_background", GameSettingsTab.Audio, "", Tr.N("Mute in background"),
            Tr.N("Silences the game while another window has the focus. The sound comes back when you switch to the game."), OffOn),
        Row("audio_output", GameSettingsTab.Audio, "", Tr.N("Audio output"), "",
            new GameChoice[]
            {
                new(0, Tr.N("Auto"), Tr.N("5.1 when the default output device has 5.1 or more speakers, else stereo.")),
                new(1, "Stereo", Tr.N("Stereo, whatever the device has.")),
                new(2, "5.1", Tr.N("5.1, whatever the device has. Mixed down on stereo speakers.")), new(3, "Mono"),
            }),
        Row("microphone", GameSettingsTab.Audio, "", Tr.N("Microphone"),
            Tr.N("What the ocarina hears when the game's microphone option is on (playing an instrument, or humming)."),
            new GameChoice[] { new(0, Tr.N("Off")), new(1, Tr.N("Default")) }),

        Row("fps_counter", GameSettingsTab.Gameplay, "", Tr.N("FPS counter"),
            Tr.N("Frames per second in the top right corner, and as much more as you choose."),
            new GameChoice[] { new(0, Tr.N("Off")), new(1, "FPS"), new(2, Tr.N("Frame time")), new(3, Tr.N("Graph")), new(4, Tr.N("Breakdown")), new(5, "Dev") }),
        Row("fps_counter_position", GameSettingsTab.Gameplay, "", Tr.N("FPS counter position"), "",
            new GameChoice[] { new(0, Tr.N("Top right")), new(1, Tr.N("Top left")), new(2, Tr.N("Bottom right")), new(3, Tr.N("Bottom left")) }),
        Row("menu_size", GameSettingsTab.Gameplay, "", Tr.N("Menu size"),
            Tr.N("How large the game's own menu, the FPS counter and the start-up screen are drawn."),
            new GameChoice[] { new(1, Tr.N("Small")), new(2, Tr.N("Medium")), new(3, Tr.N("Large")) }),
        Row("game_speed", GameSettingsTab.Gameplay, "", Tr.N("Game speed"), Tr.N("How the game keeps time when it runs below 60 fps."),
            new GameChoice[]
            {
                new(1, Tr.N("Real time"), Tr.N("Normal speed down to 15 fps, by taking longer steps.")),
                new(0, Tr.N("Per frame"), Tr.N("A step each frame: the game slows down whenever it runs below 60 fps.")),
            }, custom: true),
        Number("field_of_view", GameSettingsTab.Gameplay, "", Tr.N("Field of view"),
               Tr.N("How much of the world you see: 100% is the original view. Higher is wider, lower is closer. Changes apply at once during gameplay. Cutscenes keep their own view."),
               50, 150, 5),
        Row("text_speed", GameSettingsTab.Gameplay, "", Tr.N("Text speed"), Tr.N("How fast the letters of dialogue and other messages appear."),
            new GameChoice[] { new(0, "Normal"), new(1, "2x"), new(2, "4x"), new(3, Tr.N("Instant")) }),
        Row("text_size", GameSettingsTab.Gameplay, "", Tr.N("Text size"), Tr.N("How large the text of dialogue, Navi and signs is drawn."),
            new GameChoice[] { new(0, Tr.N("Original")), new(1, "110%"), new(2, "125%"), new(3, "150%"), new(4, "175%") }),
        Row("skip_title_screen", GameSettingsTab.Gameplay, "", Tr.N("Skip title screen"),
            Tr.N("Starts a launch with the most recent saved game: presses through the title screen and its file list. Does nothing until the game has a save."), OffOn),
        Row("skip_opening", GameSettingsTab.Gameplay, "", Tr.N("Skip opening"),
            Tr.N("Skips the new-game opening (the story movie and Navi waking Link) and leaves later cutscenes, the Deku Tree meeting, and the title screen alone."), OffOn),
        Row("discord_status", GameSettingsTab.Gameplay, "", Tr.N("Discord status"),
            Tr.N("Shows \"Playing timeLink\" and the time played in your Discord status, while Discord runs on this PC."), OffOn),

        Row("controller_in_background", GameSettingsTab.Controls, "", Tr.N("Controller in background"),
            Tr.N("Whether the controller plays the game while another window has the focus."), OffOn),
        Row("button_prompts", GameSettingsTab.Controls, "", Tr.N("Button prompts"),
            Tr.N("The button icons the game shows, in its texts and menus: those of this controller, for the buttons your controls put each action on."),
            new GameChoice[]
            {
                new(0, Tr.N("Auto")), new(1, "Switch"), new(2, "Xbox"), new(3, "PlayStation 4"), new(4, "PlayStation 5"), new(5, "Steam Deck"),
                new(6, Tr.N("Keyboard")),
            }),
        Row("mouse_camera", GameSettingsTab.Controls, "", Tr.N("Mouse camera"), "",
            new GameChoice[]
            {
                new(0, Tr.N("As the stick"), Tr.N("The mouse stands in for the right stick, with its curve and top speed.")),
                new(1, Tr.N("Native"), Tr.N("The mouse turns the camera itself, one to one, as in a PC game.")),
                new(2, Tr.N("Off"), Tr.N("The mouse plays no part: a click in the window doesn't capture it. For a controller or the keyboard alone.")),
            }),
        Number("mouse_sensitivity", GameSettingsTab.Controls, "", Tr.N("Mouse sensitivity"),
               Tr.N("How far the camera turns for a mouse movement, with either Mouse camera: at 1.00 native look turns 0.1 degree a count. The - and = keys change it in game too."),
               10, 500, 10, "0.00"),
        Row("invert_mouse_vertical", GameSettingsTab.Controls, "", Tr.N("Invert mouse vertical"), Tr.N("Swaps up and down for the mouse."), OffOn),
        Row("disable_camera_centering", GameSettingsTab.Controls, "", Tr.N("Disable camera centering"),
            Tr.N("Stops the camera gradually turning toward the direction you move, useful with native mouse look. Off keeps the game's standard behavior. Manual camera controls and recentering still work."), OffOn),
        Number("camera_speed", GameSettingsTab.Controls, "", Tr.N("Camera speed"),
               Tr.N("How fast the right stick turns the camera, in percent of the game's own speed; the camera keys too, and the mouse with Mouse camera As the stick. The game's own camera speed setting still applies."),
               50, 400, 25),
        Row("invert_camera_x", GameSettingsTab.Controls, "", Tr.N("Invert camera X"),
            Tr.N("Inverts horizontal look (left/right) on the right analog stick."), OffOn),
        Row("invert_camera_y", GameSettingsTab.Controls, "", Tr.N("Invert camera Y"),
            Tr.N("Inverts vertical look (up/down) on the right analog stick."), OffOn),
        Row("stick_dead_zone", GameSettingsTab.Controls, "", Tr.N("Stick dead zone"),
            Tr.N("How far a stick moves from center in any direction before the game sees it. Lower for a precise stick, higher for one that drifts. The game's own dead zone still follows."),
            new GameChoice[] { new(0, Tr.N("Default (24%)")), new(1, "5%"), new(2, "10%"), new(3, "15%"), new(4, "20%"), new(5, "30%") }),
        Number("rumble_strength", GameSettingsTab.Controls, "", Tr.N("Rumble strength"),
               Tr.N("How strongly the controller rumbles, in percent of the game's rumble. Off turns it off."), 0, 150, 25),
        Row("walk_mode", GameSettingsTab.Controls, "", Tr.N("Walk mode"),
            Tr.N("How the Walk key makes Link walk with the movement keys: while it is held, or from one press to the next. It is Caps Lock unless the Controls page changes it."),
            new GameChoice[] { new(0, Tr.N("Hold")), new(1, Tr.N("Toggle")) }),
        Number("walk_speed", GameSettingsTab.Controls, "", Tr.N("Walk speed"),
               Tr.N("How far the movement keys tilt the stick while Link walks, in percent of the whole way. Controllers, the mouse and the camera keys are not changed."),
               15, 90, 5),
        Row("menu_shortcut", GameSettingsTab.Controls, "", Tr.N("Menu shortcut"),
            Tr.N("Which keys open and close the game's own menu. F1 always does."),
            new GameChoice[] { new(2, Tr.N("Insert, F1 or Esc")), new(0, Tr.N("Insert or F1")), new(1, Tr.N("F1 only")) }),
        Row("compact_menu_key", GameSettingsTab.Controls, "", Tr.N("Compact menu key"),
            Tr.N("Which key switches between the full menu and the compact bar (or opens directly to the compact bar when held with the menu shortcut)."),
            new GameChoice[] { new(0, Tr.N("Right Shift")), new(1, Tr.N("Right Ctrl")) }),
        Row("motion_controls", GameSettingsTab.Controls, Motion, Tr.N("Motion controls"),
            Tr.N("Aims and looks with the controller's gyroscope where the game uses motion, as on the Switch. Works with Switch Pro controllers and pads in Switch mode, DualSense and DualShock 4."), OffOn),
        Number("motion_sensitivity_x", GameSettingsTab.Controls, Motion, Tr.N("Motion sensitivity X"),
               Tr.N("How far the aim moves left and right for a given turn of the controller. 100% is the console's own."), 10, 600, 10),
        Number("motion_sensitivity_y", GameSettingsTab.Controls, Motion, Tr.N("Motion sensitivity Y"),
               Tr.N("How far the aim moves up and down for a given tilt of the controller. 100% is the console's own."), 10, 300, 10),
        Row("invert_motion_x", GameSettingsTab.Controls, Motion, Tr.N("Invert motion X"), Tr.N("Turns the motion aim's left and right around."), OffOn),
        Row("invert_motion_y", GameSettingsTab.Controls, Motion, Tr.N("Invert motion Y"), Tr.N("Turns the motion aim's up and down around."), OffOn),
        Row("motion_deadzone", GameSettingsTab.Controls, Motion, Tr.N("Motion deadzone"),
            Tr.N("How slow a turn counts as none, the console's three settings: Standard is its own. High steadies a pad that jitters when held still; Low keeps the smallest movements."),
            new GameChoice[] { new(0, Tr.N("Low")), new(1, Tr.N("Standard")), new(2, Tr.N("High")) }),
    };

    /// The menu's rows that stay in the game: they need what only the running game knows (the graphics cards' order, the controls'
    /// bindings), have a place in the launcher already (the game's language), or are for debugging
    public static readonly string[] InGameOnly =
    {
        "gpu_device", "layout_preset", "game_language", "menu_language", "debug_tools", "damage_taken", "descriptor_reuse", "sampler_cache",
        "robust_buffers", "astc_as_rgba8", "intel_shader_compiles", "intel_quick_compute_builds",
        "screenshot_key",   // (a key, as the button and key bindings are)
    };

    // ---- the file ----

    /// A settings file's lines as the game reads them: a key's last line wins
    public static Dictionary<string, string> Parse(string text)
    {
        var values = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach (var line in text.Split('\n'))
            if (SettingsCarry.Line(line) is ({ } key, var value)) values[key] = value;
        return values;
    }

    /// The text with the edits in it (null: the key's lines removed), every other line as it was
    public static string Apply(string text, IReadOnlyDictionary<string, string?> edits)
    {
        var eol = text.Contains("\r\n") ? "\r\n" : "\n";
        var lines = text.Split('\n').Select(l => l.TrimEnd('\r')).ToList();
        if (lines.Count > 0 && lines[^1].Length == 0) lines.RemoveAt(lines.Count - 1);
        var done = new HashSet<string>(StringComparer.Ordinal);
        var result = new List<string>();
        foreach (var line in lines)
        {
            if (SettingsCarry.Line(line).Key is not { } key || !edits.TryGetValue(key, out var value)) result.Add(line);
            else if (value != null && done.Add(key)) result.Add(key + "=" + value);
        }
        result.AddRange(edits.Where(e => e.Value != null && !done.Contains(e.Key)).Select(e => e.Key + "=" + e.Value));
        return string.Join(eol, result) + eol;
    }

    /// The file's settings: null when it has none of the player's yet (the game has not run), or cannot be read or written
    /// (usable false: a link, a folder, too large)
    public static Dictionary<string, string>? Load(string path, out bool usable) =>
        SettingsCarry.Read(path, out usable) is { } text && SettingsCarry.HasSettings(text) ? Parse(text) : null;

    /// The edits written into the file as it is now. False, with nothing written, while timeLink runs (it writes the file whole from
    /// its own copy) or when the file is gone. IOException or UnauthorizedAccessException when the write fails (the file as it was)
    public static bool Save(string path, IReadOnlyDictionary<string, string?> edits, Func<bool> running)
    {
        if (running()) return false;
        if (SettingsCarry.Read(path, out _) is not { } text) return false;
        AtomicFile.Write(path, Apply(text, edits));
        return true;
    }

    // ---- the rows' rules, as the menu has them ----

    static int Int(IReadOnlyDictionary<string, string> file, string key, int missing = 0) =>
        file.TryGetValue(key, out var v) ? int.TryParse(v, NumberStyles.Integer, CultureInfo.InvariantCulture, out var n) ? n : 0 : missing;

    // (gpu/vk/upscaler_rows.h: the engines, their Native, their steps and the shares' percents)
    static readonly int[] Percent = { 0, 100, 75, 67, 50, 58, 33, 42, 83, 92 };
    static int Engine(int upscaler) => upscaler == 2 ? 1 : upscaler == 5 ? 4 : upscaler;
    static int NativeOf(int engine) => engine == 1 ? 2 : engine == 4 ? 5 : -1;
    static int[] Steps(int engine) => engine switch
    {
        1 or 4 => new[] { 0, Native, 9, 8, 2, 3, 5, 4, 6 },
        3 => new[] { 0, 1, 9, 8, 2, 3, 5, 4, 6 },
        6 => new[] { 0, 1, 2, 3, 4, 6 },
        _ => new[] { 0, 1, 2, 3, 4 },
    };

    /// A Render resolution as the engine's nearest step, the larger on a tie (upscaler_rows.h snap_render)
    static int Snap(int engine, int value)
    {
        if (value <= 0 || value >= Percent.Length) return 0;
        var steps = Steps(engine);
        if (steps.Contains(value)) return value;
        return steps.Where(s => s > 0).OrderBy(s => Math.Abs(Percent[s] - Percent[value])).ThenByDescending(s => Percent[s]).First();
    }

    static (int W, int H) Size(IReadOnlyDictionary<string, string> file)
    {
        var text = file.GetValueOrDefault("output_res", "");
        var sides = text.Split('x', 'X');
        if (sides.Length == 2 && int.TryParse(sides[0], out var w) && int.TryParse(sides[1], out var h) && SizeOk(w &= ~7, h &= ~7)) return (w, h);
        // (the numbers saved before the sizes: vk_menu.cpp kOutputs)
        return Int(file, "output_res") switch { 1 => (2560, 1440), 2 => (3840, 2160), 3 => (1920, 1080), 4 => (5120, 1440), 5 => (5120, 2880), _ => (2048, 1152) };
    }

    /// (host/hos_wide_size.h hos_output_size_valid)
    static bool SizeOk(int w, int h) =>
        w is >= 640 and <= 32767 && h is >= 360 and <= 32767 && (long)w * h <= 5120L * 2880 && (long)w * 4 >= (long)h * 5 && (long)w * 9 <= (long)h * 48;

    /// (host/hos_wide_size.h hos_output_own_shape: more than 1 % off 16:9)
    static bool HasOwnShape((int W, int H) s) => Math.Abs((double)s.W / s.H / (16.0 / 9.0) - 1) > 0.01;

    static int Pack(int w, int h) => w << 16 | h;

    /// Whether the row is on the page: its line is in the file, and what the menu shows it for is so (its row_shown). Not either a
    /// row the game would move at its start, in a file from before that row's change (HookshotSettings.Migrated)
    public static bool Shown(IReadOnlyDictionary<string, string> file, GameSetting s, GameSettingsPc pc)
    {
        if (!file.ContainsKey(s.Key)) return false;
        var version = Int(file, "options_version", -1);
        if (HookshotSettings.Migrated.Any(m => m.Key == s.Key && version < m.Since)) return false;
        bool Gpu(string maker) => pc.Gpus is not { Count: > 0 } gpus || gpus.Contains(maker);
        return s.Key switch
        {
            "dlss_model" => Engine(Int(file, "dlss")) == 1,
            "nvidia_reflex" => Gpu(SystemInfo.Nvidia),
            "amd_anti-lag_2" => Gpu(SystemInfo.Amd),
            "hdr_paper_white" or "hdr_peak_brightness" or "hdr_contrast" => Int(file, "hdr") != 0,
            "hdr_tone_mapper" => Int(file, "hdr") == 2,
            _ => true,
        };
    }

    /// The row's value as the page shows it: within its range, on a step
    public static int Value(IReadOnlyDictionary<string, string> file, GameSetting s)
    {
        var v = Int(file, s.Key);
        switch (s.Key)
        {
            case "dlss": return Engine(v);
            case "resolution":
                var upscaler = Int(file, "dlss");
                return Engine(upscaler) != upscaler ? Native : Snap(upscaler, v);
            case "output_res": var (w, h) = Size(file); return Pack(w, h);
            case "ultrawide": return HasOwnShape(Size(file)) ? OwnShape : v != 0 ? 1 : 0;
        }
        return s.IsNumber ? Math.Clamp(v, s.Min, s.Max) : v;
    }

    /// The row's choices on this PC, the file's own value always among them
    public static IReadOnlyList<GameChoice> ChoicesOf(IReadOnlyDictionary<string, string> file, GameSetting s, GameSettingsPc pc)
    {
        var now = Value(file, s);
        IEnumerable<GameChoice> all = s.Choices;
        if (s.Key == "output_res")
        {
            var sizes = new List<(int W, int H)> { (1280, 800), (1920, 1080), (2048, 1152), (2560, 1080), (2560, 1440), (3440, 1440), (3840, 2160),
                                                   (5120, 1440), (5120, 2160), (5120, 2880), (now >> 16, now & 0xffff) };
            var (sw, sh) = (pc.ScreenWidth & ~7, pc.ScreenHeight & ~7);
            if (SizeOk(sw, sh)) sizes.Add((sw, sh));
            all = sizes.Distinct().OrderBy(z => z.W).ThenBy(z => z.H).Select(z => new GameChoice(Pack(z.W, z.H), $"{z.W}x{z.H}"
                + (z == (sw, sh) ? Tr.T(" (native)") : z == (2048, 1152) ? Tr.T(" (reduced)") : "")));
        }
        else if (s.Key == "resolution")
        {
            var engine = Engine(Int(file, "dlss"));
            var modes = engine is 1 or 3 or 4;
            all = Steps(engine).Select(v => v == 0 ? s.Choices[0] : v == Native ? new GameChoice(v, engine == 1 ? "DLAA (100%)" : Tr.T("Native") + " (100%)")
                : new GameChoice(v, (modes ? Percent[v] switch
                {
                    67 => "Quality ", 58 => "Balanced ", 50 => "Performance ", 33 => "Ultra Performance ", _ => "",
                } : "") + Percent[v] + "%"));
        }
        else if (s.Key == "dlss")
            all = all.Where(c => c.Value == now || c.Value switch
            {
                1 => pc.MayRunDlss,
                4 => pc.Fsr4 != false,
                _ => true,
            });
        else if (s.Key == "frame_generation_by")
        {
            // (0 is DLSS FG, and where that cannot run what the game uses in its place: FSR 3.1 FG, or Auto as a version from before
            // FSR 3.1 FG names it. 2 is FSR 3.1 FG by choice: offered beside DLSS FG, and not twice)
            if (!pc.MayRunDlss) all = all.Select(c => c.Value == 0 ? c with { Text = pc.Fsr3Fg ? "FSR 3.1 FG" : Tr.N("Auto") } : c);
            all = all.Where(c => c.Value != 2 || c.Value == now || (pc.Fsr3Fg && pc.MayRunDlss));
        }
        var list = all.Where(c => c.Offered || c.Value == now).ToList();
        // (a value a newer version of the game added, or a microphone chosen by its name: kept, and shown as the game's)
        if (list.All(c => c.Value != now)) list.Add(new GameChoice(now, Tr.N("Set in the game")));
        return list;
    }

    /// Why a choice the player may look for is not in the list, null when none is missing: DLSS in a build made without it
    public static string? MissingNote(IReadOnlyDictionary<string, string> file, GameSetting s, GameSettingsPc pc) =>
        s.Key is "dlss" or "frame_generation_by" && pc.Dlss == false && (pc.Gpus is not { Count: > 0 } gpus || gpus.Contains(SystemInfo.Nvidia))
            ? Tr.N("NVIDIA DLSS is not listed: this version was built without it. Turn it on when you build or update.") : null;

    /// The lines a new value changes, with what the menu changes along with it (vk_menu.cpp set_row, apply_preset)
    public static Dictionary<string, string?> Change(IReadOnlyDictionary<string, string> file, GameSetting s, int value)
    {
        static string Text(int v) => v.ToString(CultureInfo.InvariantCulture);
        var edits = new Dictionary<string, string?>(StringComparer.Ordinal);
        if (value == Value(file, s)) return edits;
        var upscaler = Int(file, "dlss");
        switch (s.Key)
        {
            case "quality_preset":
                Preset(file, edits, value);
                return edits;
            case "dlss":   // (from one engine's Native to another's, where it has one: upscaler_rows.h step_engine)
                edits["dlss"] = Text(Engine(upscaler) != upscaler && NativeOf(value) >= 0 ? NativeOf(value) : value);
                break;
            case "resolution":   // (Native is the engine's own value, the saved share kept for when it is left)
                var engine = Engine(upscaler);
                var up = value == Native ? NativeOf(engine) : engine;
                if (up != upscaler) edits["dlss"] = Text(up);
                if (value != Native) edits["resolution"] = Text(value);
                break;
            case "output_res":
                edits["output_res"] = $"{value >> 16}x{value & 0xffff}";
                break;
            case "ultrawide":   // (from a size of its own shape: the 16:9 one as high, which the monitor's shape then widens)
                if (value == OwnShape) return edits;
                edits["ultrawide"] = Text(value);
                var size = Size(file);
                if (HasOwnShape(size))
                {
                    var wide = size.H * 16 / 9 & ~7;
                    edits["output_res"] = SizeOk(wide, size.H) ? $"{wide}x{size.H}" : "2560x1440";
                }
                break;
            case "vram_budget":   // (the player's own from now on: memory_budget=0)
                edits["vram_budget"] = Text(value);
                edits["memory_budget"] = "0";
                break;
            case "microphone":   // (a microphone kept by its name would win over Off and Default)
                edits["microphone"] = Text(value);
                edits["microphone_device"] = null;
                break;
            default:
                edits[s.Key] = Text(value);
                break;
        }
        if (s.Custom && file.ContainsKey("quality_preset")) edits["quality_preset"] = "0";
        return edits;
    }

    static void Preset(IReadOnlyDictionary<string, string> file, Dictionary<string, string?> edits, int preset)
    {
        edits["quality_preset"] = preset.ToString(CultureInfo.InvariantCulture);
        if (preset == AutoPreset)
        {
            // (the game applies Auto at its start when auto_for= is not this PC's, and keeps a VRAM budget of the player's only while
            // memory_budget= is 0: menu_auto_for_gpu, apply_auto)
            edits["auto_for"] = edits["auto_tuned"] = edits["auto_steps"] = null;
            edits["memory_budget"] = "1";
            return;
        }
        if (preset is < 1 or > 5)   // (Custom picked: the rows as they are, no preset's memory limit)
        {
            if (file.ContainsKey("vram_budget")) edits["vram_budget"] = "0";
            edits["memory_budget"] = "0";
            return;
        }
        // (vk_menu.cpp apply_preset and preset_vram_budget)
        var (resolution, upscale, sharpness, handheld, vram) = preset switch
        {
            1 => (4, 2, 30, 1, 1),
            2 => (2, 2, 30, 1, 2),
            3 => (1, 1, 30, 0, 3),
            4 => (1, 2, 40, 0, 5),
            _ => (1, 2, 50, 0, 7),
        };
        void Set(string key, int v)
        {
            if (file.ContainsKey(key)) edits[key] = v.ToString(CultureInfo.InvariantCulture);   // (only a row this version has)
        }
        Set("resolution", Snap(Engine(Int(file, "dlss")), resolution));
        Set("upscaling", upscale);
        Set("sharpness", sharpness);
        Set("frame_pacing", 1);
        Set("game_speed", 1);
        Set("handheld_profile", handheld);
        Set("vram_budget", vram);
        edits["memory_budget"] = preset.ToString(CultureInfo.InvariantCulture);
    }

    /// A number as the menu writes it: 45%, 200 nits, 1.00 (the mouse's, in hundredths)
    public static string NumberText(GameSetting s, int value) =>
        s.Format == "0.00" ? (value / 100.0).ToString("0.00", CultureInfo.InvariantCulture)
        : s.Key == "rumble_strength" && value == 0 ? Tr.T("Off") : string.Format(CultureInfo.InvariantCulture, s.Format, value);
}
