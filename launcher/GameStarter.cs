using System.Diagnostics;

namespace OpenCityBuilder.Launcher;

/// <summary>Starts the game (next to the launcher: sc4_game_linux, sc4_game.exe on Windows, sc4_game on macOS; or $OCB_GAME_BINARY)
/// on a PC game folder.</summary>
public static class GameStarter
{
    public static string GameBinary =>
        Environment.GetEnvironmentVariable("OCB_GAME_BINARY") is { Length: > 0 } binary
            ? binary
            : Path.Combine(AppContext.BaseDirectory, OperatingSystem.IsWindows() ? "sc4_game.exe" : OperatingSystem.IsMacOS() ? "sc4_game" : "sc4_game_linux");

    /// <summary>Starts the game and returns at once (the launcher then exits); throws when the binary cannot start.</summary>
    public static void Start(string gameFolder, IReadOnlyList<string> arguments)
    {
        var start = new ProcessStartInfo(GameBinary) { UseShellExecute = false };
        foreach (string argument in arguments) start.ArgumentList.Add(argument);
        start.Environment["SC4_GAME_DIR"] = gameFolder;
        using Process? game = Process.Start(start);
        if (game is null) throw new InvalidOperationException("The game did not start: " + GameBinary);
    }
}
