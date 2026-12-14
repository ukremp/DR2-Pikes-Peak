using System;
using System.Collections.Generic;
using System.IO;

namespace PikesPeak
{
    public enum MainAction { None, Install, Update, Play, Cancel }
    public enum BannerKind { None, Info, Warning, Error }
    public enum Screen { Home, Details, Log, About }
    public enum FinishOutcome { Done, Stopped, Failed, Problems, NotFinished }

    // Everything the window knows when it decides what to show.
    public class ViewInput
    {
        public StartupPlan Plan;
        public StartupInput Input;
        public string Operation;          // null, "download", "install", "update", "repair", "uninstall"
        public string ProgressTitle;
        public string ProgressDetail;
        public double ProgressPercent;
        public string TimeLeft;
        public string ProblemTitle;
        public List<string> Problems;
        public Screen Screen;
        public string Dr2Path, Dr1Path;
        public string InstalledSize;
        public bool Verified;
        public bool Checking;          // the start-up (or Check again) checks are still running
        public bool CancelAllowed;     // Cancel can stop the operation now (the build's python is running)
    }

    // What the window shows: one screen of layout B (spec 2026-12-04-installer-window-design.md section 5). Pure: the
    // window only applies it.
    public class ViewState
    {
        public string HeaderTitle, HeaderSubtitle;
        public bool SubtitleGreen;
        public bool CompactHeader;
        public string MainLabel;
        public bool MainEnabled;
        public MainAction Main;
        public string MainNote;
        public BannerKind Banner;
        public string BannerTitle, BannerText, BannerButton;
        public MainAction BannerAction;
        public bool ShowRepair, ShowDetailsLink, ShowUninstall, ShowCheckAgain, ShowSupportZipButton, ShowLogLink;
        public bool ShowProgress;
        public string ProgressTitle, ProgressDetail, TimeLeft;
        public double ProgressPercent;
        public string GamesLine;
        public string Dr2Short, Dr2Full, Dr1Short, Dr1Full;
        public string VersionLine, BuildLine;
        public bool BuildLineWarning;

        const int PathMax = 48;

        public static ViewState From(ViewInput v)
        {
            ViewState s = new ViewState();
            StartupPlan p = v.Plan;
            StartupInput i = v.Input;
            Manifest m = i != null ? i.Manifest : null;
            string installed = i != null && i.Record != null ? i.Record.ModVersion : null;
            bool busy = !string.IsNullOrEmpty(v.Operation);

            s.Dr2Full = v.Dr2Path;
            s.Dr1Full = v.Dr1Path;
            s.Dr2Short = ShortenPath(v.Dr2Path, PathMax);
            s.Dr1Short = ShortenPath(v.Dr1Path, PathMax);
            s.GamesLine = (i != null && i.HasDr2 ? "\u2713 DiRT Rally 2.0 found" : "\u2717 DiRT Rally 2.0 not found")
                + " \u00b7 " + (i != null && i.HasDr1 ? "\u2713 DiRT Rally found" : "\u2717 DiRT Rally not found");

            // Header
            if (busy)
            {
                s.HeaderTitle = v.Operation == "uninstall" ? "Removing Pikes Peak\u2026"
                    : v.Operation == "repair" ? "Repairing the menus\u2026"
                    : v.Operation == "update" ? "Updating Pikes Peak\u2026"
                    : "Building Pikes Peak\u2026";
                s.HeaderSubtitle = "Keep DiRT Rally 2.0 closed";
            }
            else if (p.Installed)
            {
                s.HeaderTitle = "Pikes Peak";
                s.HeaderSubtitle = "\u25cf Installed \u00b7 " + installed
                    + (m == null ? "" : p.UpdateAvailable ? " \u00b7 update available" : " \u00b7 up to date");
                s.SubtitleGreen = true;
            }
            else
            {
                s.HeaderTitle = "Pikes Peak for DiRT Rally 2.0";
                s.HeaderSubtitle = "DR1's 19.8 km hill climb, built on your PC";
            }

            // Main action
            if (busy)
            {
                s.Main = MainAction.Cancel;
                s.MainLabel = "Cancel";
                s.MainEnabled = v.CancelAllowed;
                s.ShowProgress = true;
                s.ShowLogLink = true;
                s.ProgressTitle = v.ProgressTitle;
                s.ProgressDetail = v.ProgressDetail;
                s.ProgressPercent = v.ProgressPercent;
                s.TimeLeft = v.TimeLeft;
            }
            else if (p.Installed)
            {
                s.Main = MainAction.Play;
                s.MainLabel = p.UpdateAvailable ? "\u25b6 Play " + installed : "\u25b6 Play";
                s.MainEnabled = p.CanPlay;
                s.MainNote = "Freeplay \u2192 PIKES PEAK tile";
                s.ShowRepair = p.CanRepair;
                s.ShowDetailsLink = true;
                s.ShowUninstall = p.CanUninstall;
            }
            else
            {
                s.Main = MainAction.Install;
                s.MainLabel = "Install Pikes Peak";
                s.MainEnabled = p.CanInstall && (i == null || i.HasDr1);
                if (m != null)
                    s.MainNote = "About 10\u2013" + m.Mod.Minutes + " minutes \u00b7 needs " + Precheck.NeededGb(m)
                        + " GB free while building";
                s.ShowDetailsLink = true;
                s.ShowUninstall = p.CanUninstall;   // only the plugin dll is left
            }

            // Banner: problems > plan warnings > offline > mod update > app update
            if (!busy)
            {
                if (v.Problems != null && v.Problems.Count > 0)
                {
                    s.Banner = BannerKind.Error;
                    s.BannerTitle = string.IsNullOrEmpty(v.ProblemTitle) ? "Something needs your attention" : v.ProblemTitle;
                    s.BannerText = string.Join(" ", v.Problems.ToArray());
                    s.MainEnabled = s.Main == MainAction.Play && s.MainEnabled;
                    s.ShowCheckAgain = true;
                    s.ShowSupportZipButton = true;
                }
                else if (p.Warnings.Count > 0)
                {
                    s.Banner = BannerKind.Error;
                    s.BannerTitle = "Something needs your attention";
                    s.BannerText = string.Join(" ", p.Warnings.ToArray());
                    s.ShowCheckAgain = true;
                    s.ShowSupportZipButton = true;
                }
                else if (p.Offline)
                {
                    s.Banner = BannerKind.Warning;
                    s.BannerTitle = "Couldn't reach GitHub";
                    s.BannerText = p.Notice;
                    s.ShowCheckAgain = true;
                }
                else if (p.UpdateAvailable)
                {
                    s.Banner = BannerKind.Info;
                    s.BannerTitle = "Pikes Peak " + m.Mod.Version + " is out";
                    s.BannerText = "Rebuilds on your PC, ~10\u2013" + m.Mod.Minutes + " min";
                    s.BannerButton = "Update";
                    s.BannerAction = MainAction.Update;
                }
                else if (p.AppUpdateAvailable)
                {
                    s.Banner = BannerKind.Info;
                    s.BannerTitle = "A new installer is available";
                    s.BannerText = "Version " + m.App.Version + " of this app";
                    s.BannerButton = "Update now";
                }
            }

            // Still checking (start-up or Check again): nothing to offer or warn about yet.
            if (v.Checking && !busy)
            {
                s.MainLabel = "Checking…";
                s.MainEnabled = false;
                s.MainNote = null;
                s.GamesLine = "Looking for your games…";
                s.Banner = BannerKind.None;
                s.ShowCheckAgain = s.ShowRepair = s.ShowUninstall = s.ShowSupportZipButton = false;
            }

            // Details screen
            if (v.Screen == Screen.Details)
            {
                s.CompactHeader = true;
                s.HeaderTitle = "Details";
                s.VersionLine = installed == null ? "Not installed"
                    : installed + (string.IsNullOrEmpty(v.InstalledSize) ? "" : " \u00b7 " + v.InstalledSize);
                if (installed != null)
                {
                    s.BuildLine = v.Verified ? "Build verified \u2713" : "Unverified build";
                    s.BuildLineWarning = !v.Verified;
                }
            }
            return s;
        }

        // The installed stage, frontend and gravel overlay archives match the release's. Only a release of the installed version can
        // say so; a newer release, or no manifest (offline), says nothing, so the install is shown as verified (it was
        // checked when it was built).
        public static bool IsVerified(InstallRecord r, Manifest m)
        {
            if (r == null) return false;
            if (m == null || m.Mod == null || r.ModVersion != m.Mod.Version) return true;
            bool stage = false, frontend = false, gravel = false;
            foreach (OwnedFile f in r.Files)
            {
                string n = Path.GetFileName(f.Path ?? "");
                if (string.Equals(n, "usa__pikes_peak.nefs", StringComparison.OrdinalIgnoreCase))
                    stage = string.Equals(f.Sha256, m.Mod.StageSha256, StringComparison.OrdinalIgnoreCase);
                if (string.Equals(n, "pikes_frontend.nefs", StringComparison.OrdinalIgnoreCase))
                    frontend = string.Equals(f.Sha256, m.Mod.FrontendSha256, StringComparison.OrdinalIgnoreCase);
                if (string.Equals(n, "usa__pikes_peak_gravel.nefs", StringComparison.OrdinalIgnoreCase))
                    gravel = string.Equals(f.Sha256, m.Mod.GravelSha256, StringComparison.OrdinalIgnoreCase);
            }
            return stage && frontend && gravel;
        }

        // The window is 620 high unless the screen's work area is smaller (a 1080p screen at 175% has about 569): then
        // it fits with a small margin, rounded down to 10; the screens scroll inside it.
        public static double WindowHeight(double workAreaHeight)
        {
            return Math.Min(620, Math.Floor((workAreaHeight - 8) / 10) * 10);
        }

        // How an Install/Update/Repair ended. A finished install wins over a late Cancel.
        public static FinishOutcome Outcome(bool userCancelled, Exception error, InstallResult r)
        {
            if (error == null && r != null && r.Ok) return FinishOutcome.Done;
            if (userCancelled) return FinishOutcome.Stopped;
            if (error != null) return FinishOutcome.Failed;
            if (r != null && r.Problems != null && r.Problems.Count > 0) return FinishOutcome.Problems;
            return FinishOutcome.NotFinished;
        }

        // Keeps the drive and root, the start of the next folder and the last folder: "<root>Steam…\DiRT Rally 2.0".
        public static string ShortenPath(string path, int max)
        {
            if (string.IsNullOrEmpty(path) || path.Length <= max) return path;
            string root = Path.GetPathRoot(path) ?? "";
            string last = Path.GetFileName(path.TrimEnd('\\', '/'));
            string tail = "\u2026\\" + last;
            int room = max - root.Length - tail.Length;
            if (room <= 0) return (root + tail).Length <= max ? root + tail : "\u2026\\" + last;
            string middle = path.Substring(root.Length, Math.Min(room, path.Length - root.Length));
            return root + middle + tail;
        }
    }
}
