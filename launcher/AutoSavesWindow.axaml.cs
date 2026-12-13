using System.Collections.ObjectModel;
using Avalonia.Controls;
using Avalonia.Interactivity;

namespace OpenCityBuilder.Launcher;

/// <summary>The autosaves of the save folder, newest first; Restore puts the chosen one back as its city's save (AutoSaves.Restore),
/// after a second press to confirm.</summary>
public partial class AutoSavesWindow : Window
{
    public ObservableCollection<AutoSave> Saves { get; } = [];
    readonly string saveFolder;
    AutoSave? confirming;   // the autosave a first Restore press asked about

    public AutoSavesWindow() : this(Diagnostics.SaveFolder) { }

    public AutoSavesWindow(string saveFolder)
    {
        this.saveFolder = saveFolder;
        InitializeComponent();
        DataContext = this;
        Status.Text = "Looking for autosaves…";
        _ = LoadAsync();
    }

    async Task LoadAsync()
    {
        List<AutoSave> found = await Task.Run(() => AutoSaves.Find(saveFolder));   // the disk: off the UI thread
        Saves.Clear();
        foreach (AutoSave save in found) Saves.Add(save);
        Empty.IsVisible = Saves.Count == 0;
        Status.Text = Saves.Count == 0 ? "" : Saves.Count == 1 ? "One save." : $"{Saves.Count} saves.";
    }

    void OnSelectionChanged(object? sender, SelectionChangedEventArgs e)
    {
        confirming = null;
        RestoreButton.Content = "Restore";
        RestoreButton.IsEnabled = List.SelectedItem is AutoSave;
    }

    async void OnRestore(object? sender, RoutedEventArgs e)
    {
        if (List.SelectedItem is not AutoSave save) return;
        if (confirming != save)
        {
            confirming = save;
            RestoreButton.Content = "Restore: Sure?";
            Status.Text = $"Press again to put {save.City} back as it was at {save.When}. The save it replaces is kept with the autosaves.";
            return;
        }
        confirming = null;
        RestoreButton.Content = "Restore";
        RestoreButton.IsEnabled = false;
        string? failed = await Task.Run(() => AutoSaves.Restore(save, saveFolder));   // the disk: off the UI thread
        await LoadAsync();
        Status.Text = failed ?? $"{save.City} restored to {save.When}. Its previous save is kept with the autosaves.";
    }

    void OnClose(object? sender, RoutedEventArgs e) => Close();
}
