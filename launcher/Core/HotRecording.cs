using System.Globalization;

namespace TimeLinkLauncher.Core;

/// The recording of which of the game's code runs most: the game writes it while the player plays (timeLink's host/hot_record.c,
/// Variable names the file), and make_game.py builds that code at the higher level (nx2/hot_list.py, BuildVariable). One file for
/// every version, in the launcher's home: addresses in the game and counts, made from playing, so it never leaves the PC (no log or
/// bug report has it)
public static class HotRecording
{
    public const string Variable = "HOS_HOT_RECORD";
    public const string BuildVariable = "TIMELINK_HOT_RECORDING";
    const string Head = "timeLink hot code 1";

    /// The minutes of play in a recording; null when there is none, or the file is not one
    public static int? Minutes(string path)
    {
        try
        {
            using var file = new StreamReader(path);
            if (file.ReadLine() != Head || file.ReadLine() is not { } line || !line.StartsWith("seconds ", StringComparison.Ordinal)) return null;
            return long.TryParse(line.AsSpan(8), NumberStyles.None, CultureInfo.InvariantCulture, out var s) ? (int)Math.Min(s / 60, int.MaxValue) : null;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return null; }
    }
}
