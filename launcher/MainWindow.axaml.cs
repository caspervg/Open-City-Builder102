using System.Collections.ObjectModel;
using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.Platform.Storage;
using Avalonia.Threading;

namespace OpenCityBuilder.Launcher;

public partial class MainWindow : Window
{
    public ObservableCollection<GameInstall> Found { get; } = [];

    public MainWindow()
    {
        InitializeComponent();
        DataContext = this;
        Intro.Text = "Open City Builder plays on the files of your own installed copy of the game (the GOG, Steam or disc edition" +
                     (OperatingSystem.IsWindows() ? "" : ", run under Wine or Proton") + "). Pick the folder that holds SimCity_1.dat.";
        Status.Text = "Looking for the game…";
        _ = ScanAsync();
    }

    async Task ScanAsync()
    {
        string? saved = LauncherSettings.Load().GameFolder;
        List<GameInstall> installs = await Task.Run(() => GameLocator.FindInstalls());   // file system walk: off the UI thread
        bool savedValid = saved is not null && await Task.Run(() => GameLocator.IsGameFolder(saved));
        if (savedValid && !installs.Any(i => i.Folder == saved)) installs.Insert(0, new GameInstall(saved!, "Chosen before"));
        foreach (GameInstall install in installs) Found.Add(install);
        GameInstall? fontSource = savedValid ? installs.FirstOrDefault(i => i.Folder == saved) : installs.FirstOrDefault();
        if (fontSource is not null) GameFonts.Apply(fontSource.Folder);
        Empty.IsVisible = Found.Count == 0;
        Empty.Text = "No installed copy was found in Steam or in a Wine prefix.\nUse Browse… to pick its folder.";
        Status.Text = saved is not null && !savedValid ? "The folder chosen before is gone or incomplete: " + saved
                    : Found.Count == 0 ? "" : Found.Count == 1 ? "Found one installed copy." : $"Found {Found.Count} installed copies.";
        if (Found.Count > 0) Installs.SelectedIndex = savedValid ? Found.ToList().FindIndex(i => i.Folder == saved) : 0;
        if (Program.Notice is { } notice) Status.Text = notice;
    }

    void OnSelectionChanged(object? sender, SelectionChangedEventArgs e) => Play.IsEnabled = Installs.SelectedItem is GameInstall;

    async void OnBrowse(object? sender, RoutedEventArgs e)
    {
        IReadOnlyList<IStorageFolder> picked = await StorageProvider.OpenFolderPickerAsync(new FolderPickerOpenOptions
        {
            Title = "Choose the game folder (the one with SimCity_1.dat)",
            AllowMultiple = false,
        });
        if (picked.Count == 0 || picked[0].TryGetLocalPath() is not { } path) return;
        Status.Text = "Checking " + path + "…";
        string? folder = await Task.Run(() => GameLocator.FindGameFolderBelow(path));
        if (folder is null)
        {
            Status.Text = "No game files in " + path + ". Pick the folder that holds SimCity_1.dat and the Apps folder.";
            return;
        }
        GameInstall? install = Found.FirstOrDefault(i => i.Folder == folder);
        if (install is null) { install = new GameInstall(folder, "Chosen folder"); Found.Insert(0, install); }
        Empty.IsVisible = false;
        Installs.SelectedItem = install;
        GameFonts.Apply(folder);
        Status.Text = folder == path ? "" : "Found the game in " + folder;
    }

    async void OnPlay(object? sender, RoutedEventArgs e)
    {
        if (Installs.SelectedItem is not GameInstall install) return;
        try
        {
            LauncherSettings settings = LauncherSettings.Load();
            settings.GameFolder = install.Folder;
            settings.Save();
            DateTime started = DateTime.UtcNow;
            var game = GameStarter.Start(install.Folder, Program.GameArguments);
            Hide();   // out of the game's way while the start is watched
            string? failed = await GameStarter.WatchStartAsync(game, started);
            if (failed is null) { Close(); return; }
            Status.Text = failed;
            Show();
            Activate();
        }
        catch (Exception ex)
        {
            Status.Text = "The game could not start: " + ex.Message;
        }
    }

    void OnQuit(object? sender, RoutedEventArgs e) => Close();

    // The folder the game writes its session logs and crash reports to (the game's own StateDirectoryPath), in the file manager.
    async void OnLogs(object? sender, RoutedEventArgs e)
    {
        string folder = Diagnostics.StateFolder;
        Directory.CreateDirectory(folder);
        if (!await Launcher.LaunchDirectoryInfoAsync(new DirectoryInfo(folder))) Status.Text = "The logs are in " + folder;
    }

    // One zip of the logs, crash reports and configuration log for a bug report, saved where the player picks (the system's
    // save dialog: the desktop portal on Linux).
    async void OnCollect(object? sender, RoutedEventArgs e)
    {
        IStorageFile? file = await StorageProvider.SaveFilePickerAsync(new FilePickerSaveOptions
        {
            Title = "Save the diagnostics for a bug report",
            SuggestedFileName = "open-city-builder-diagnostics-" + DateTime.Now.ToString("yyyyMMdd-HHmm") + ".zip",
            DefaultExtension = "zip",
            FileTypeChoices = [new FilePickerFileType("Zip archive") { Patterns = ["*.zip"] }],
        });
        if (file?.TryGetLocalPath() is not { } path) return;
        Status.Text = "Collecting…";
        try
        {
            int count = await Task.Run(() => Diagnostics.Collect(path));   // file reads and compression: off the UI thread
            Status.Text = $"Saved {count} files to {path}. Your user name, computer name and home folder are replaced in them; " +
                          "attach the zip to your bug report.";
        }
        catch (Exception ex) { Status.Text = "The diagnostics could not be saved: " + ex.Message; }
    }
}
