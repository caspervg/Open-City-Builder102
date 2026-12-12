using Avalonia;

namespace OpenCityBuilder.Launcher;

/// <summary>
/// open-city-builder [--choose-game] [--probe] [game arguments...]
///   A saved game folder that is still valid starts the game at once; otherwise (or with --choose-game) the window opens.
///   --probe prints the game folders found, one per line (source TAB folder), and exits: 0 = at least one, 1 = none.
/// Every other argument is passed to the game.
/// </summary>
public static class Program
{
    public static bool ChooseGame { get; private set; }
    public static List<string> GameArguments { get; } = [];

    [STAThread]
    public static int Main(string[] args)
    {
        foreach (string arg in args)
        {
            if (arg == "--choose-game") ChooseGame = true;
            else if (arg == "--probe") return Probe();
            else GameArguments.Add(arg);
        }
        if (!ChooseGame && LauncherSettings.Load().GameFolder is { } saved && GameLocator.IsGameFolder(saved))
        {
            try { GameStarter.Start(saved, GameArguments); return 0; }
            catch (Exception e) { Console.Error.WriteLine(e.Message); }   // the window explains it
        }
        return BuildAvaloniaApp().StartWithClassicDesktopLifetime(args);
    }

    static int Probe()
    {
        List<GameInstall> installs = GameLocator.FindInstalls();
        foreach (GameInstall install in installs) Console.WriteLine(install.Source + "\t" + install.Folder);
        return installs.Count > 0 ? 0 : 1;
    }

    public static AppBuilder BuildAvaloniaApp() => AppBuilder.Configure<App>().UsePlatformDetect().WithInterFont().LogToTrace();
}
