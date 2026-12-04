using System;
using System.IO;
using System.Reflection;
using System.Windows;
using System.Windows.Markup;

namespace PikesPeak
{
    // The window's XAML is embedded in the exe (build.cmd /resource:) and parsed at start-up: csc has no XAML build
    // task, so there is no x:Class and no BAML. Window XAML refers to the theme only through DynamicResource;
    // LoadWindow merges Theme.xaml into the window's resources after parsing.
    public static class XamlAssets
    {
        // Every x:Name the window code looks up (MainWindow.cs). Tests check each one exists.
        public static readonly string[] MainWindowNames =
        {
            "TitleBar", "VersionText", "MinimizeButton", "CloseButton", "HeaderArt", "HeaderTitle", "HeaderSubtitle",
            "HomePanel", "Banner", "BannerTitle", "BannerText", "BannerButton", "MainButton", "MainNote", "ProgressCard",
            "ProgressTitle", "ProgressDetail", "ProgressBar", "TimeLeft", "GamesCard", "GamesLine", "DetailsLink",
            "SecondaryRow", "RepairButton", "DetailsButton", "UninstallLink", "CheckAgainButton", "SupportZipButton",
            "ShowLogLink", "DetailsPanel", "Dr2Path", "Dr2Change", "Dr1Path", "Dr1Change", "VersionLine", "BuildLine",
            "OpenLogButton", "OpenFolderButton", "BackButton", "LogPanel", "LogText", "CopyLogButton", "LogBackButton",
            "AboutPanel", "AboutBackButton", "AboutGitHubLink", "FooterWhatIs", "FooterSupportZip", "FooterGitHub",
        };

        public static object Load(string name)
        {
            using (Stream s = typeof(XamlAssets).Assembly.GetManifestResourceStream(name))
            {
                if (s == null) throw new InvalidOperationException("embedded XAML " + name + " is missing");
                return XamlReader.Load(s);
            }
        }

        // The app icon (installer\app.ico, drawn by installer\make_icon.py), for the window and the taskbar.
        public static System.Windows.Media.ImageSource AppIcon()
        {
            using (Stream s = typeof(XamlAssets).Assembly.GetManifestResourceStream("app.ico"))
            {
                if (s == null) return null;
                System.Windows.Media.Imaging.IconBitmapDecoder d = new System.Windows.Media.Imaging.IconBitmapDecoder(s,
                    System.Windows.Media.Imaging.BitmapCreateOptions.None, System.Windows.Media.Imaging.BitmapCacheOption.OnLoad);
                return d.Frames.Count > 0 ? d.Frames[0] : null;
            }
        }

        public static ResourceDictionary Theme()
        {
            return (ResourceDictionary)Load("Theme.xaml");
        }

        public static Window LoadWindow(string name)
        {
            Window w = (Window)Load(name);
            w.Resources.MergedDictionaries.Add(Theme());
            return w;
        }
    }
}
