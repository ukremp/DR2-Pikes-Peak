using System;
using System.Collections.Generic;
using System.IO;

namespace PikesPeak
{
    // What the new window shows in each state (spec 2026-12-04-installer-window-design.md section 5).
    public static class ViewStateTests
    {
        static readonly string Poc = Path.Combine(Path.GetTempPath(), @"pk_v\DR2\_pikes_peak_poc");

        static Manifest Man(string modVersion)
        {
            Manifest m = new Manifest();
            m.Schema = 1;
            m.Mod = new ModEntry();
            m.Mod.Version = modVersion;
            m.Mod.DiskBytes = 13539135628;
            m.Mod.Minutes = 30;
            m.App = new AppEntry();
            m.App.Version = "1.0.0";
            m.App.Url = "https://example.test/app.exe";
            m.App.Sha256 = new string('A', 64);
            return m;
        }

        static InstallRecord Rec(string version)
        {
            InstallRecord r = new InstallRecord();
            r.ModVersion = version;
            OwnedFile f = new OwnedFile();
            f.Path = Poc + @"\pikes_frontend.nefs";
            f.Sha256 = new string('B', 64);
            r.Files.Add(f);
            return r;
        }

        static ViewInput In(Manifest m, InstallRecord r)
        {
            StartupInput i = new StartupInput();
            i.Manifest = m;
            i.Record = r;
            i.Poc = Poc;
            i.HasDr1 = true;
            i.HasDr2 = true;
            i.AppVersion = "1.0.0";
            ViewInput v = new ViewInput();
            v.Input = i;
            v.Plan = StartupPlan.Build(i);
            v.Screen = Screen.Home;
            return v;
        }

        public static void View_FirstStart()
        {
            ViewState s = ViewState.From(In(Man("1.0.0"), null));
            Assert.Equal("Pikes Peak for DiRT Rally 2.0", s.HeaderTitle, "title");
            Assert.Equal("DR1's 19.8 km hill climb, built on your PC", s.HeaderSubtitle, "subtitle");
            Assert.Equal(MainAction.Install, s.Main, "main action");
            Assert.Equal("Install Pikes Peak", s.MainLabel, "label");
            Assert.True(s.MainEnabled, "enabled");
            Assert.True(s.MainNote.StartsWith("About 10\u201330 minutes \u00b7 needs 17 GB free"), "note: " + s.MainNote);
            Assert.Equal("\u2713 DiRT Rally 2.0 found \u00b7 \u2713 DiRT Rally found", s.GamesLine, "games");
            Assert.True(s.ShowDetailsLink, "details link");
            Assert.Equal(BannerKind.None, s.Banner, "no banner");
        }

        public static void View_FirstStartMissingGame()
        {
            ViewInput v = In(Man("1.0.0"), null);
            v.Input.HasDr1 = false;
            v.Plan = StartupPlan.Build(v.Input);
            ViewState s = ViewState.From(v);
            Assert.True(s.GamesLine.Contains("\u2717 DiRT Rally not found"), "games: " + s.GamesLine);
            Assert.True(!s.MainEnabled, "install disabled without DR1");
        }

        public static void View_BuildingMainIsCancel()
        {
            ViewInput v = In(Man("1.0.0"), null);
            v.Operation = "install";
            v.ProgressTitle = "Trees and forest";
            v.ProgressDetail = "step 4 of 7 \u00b7 58%";
            v.ProgressPercent = 58;
            v.CancelAllowed = true;
            ViewState s = ViewState.From(v);
            Assert.Equal("Building Pikes Peak\u2026", s.HeaderTitle, "title");
            Assert.Equal("Keep DiRT Rally 2.0 closed", s.HeaderSubtitle, "subtitle");
            Assert.Equal(MainAction.Cancel, s.Main, "cancel");
            Assert.Equal("Cancel", s.MainLabel, "label");
            Assert.True(s.MainEnabled, "cancel enabled");
            Assert.True(s.ShowProgress && s.ShowLogLink, "progress and log link");
            Assert.Equal("Trees and forest", s.ProgressTitle, "step");
            Assert.Equal(58.0, s.ProgressPercent, "percent");
            Assert.True(!s.ShowRepair && !s.ShowUninstall, "no maintenance while building");
        }

        public static void View_Installed()
        {
            ViewState s = ViewState.From(In(Man("1.0.0"), Rec("1.0.0")));
            Assert.Equal("Pikes Peak", s.HeaderTitle, "title");
            Assert.Equal("\u25cf Installed \u00b7 1.0.0 \u00b7 up to date", s.HeaderSubtitle, "subtitle");
            Assert.True(s.SubtitleGreen, "green");
            Assert.Equal(MainAction.Play, s.Main, "play");
            Assert.Equal("\u25b6 Play", s.MainLabel, "label");
            Assert.Equal("Freeplay \u2192 PIKES PEAK tile", s.MainNote, "note");
            Assert.True(s.ShowRepair && s.ShowDetailsLink && s.ShowUninstall, "secondary row");
            Assert.Equal(BannerKind.None, s.Banner, "no banner");
        }

        public static void View_UpdateAvailable()
        {
            ViewState s = ViewState.From(In(Man("1.1.0"), Rec("1.0.0")));
            Assert.Equal(BannerKind.Info, s.Banner, "info banner");
            Assert.Equal("Pikes Peak 1.1.0 is out", s.BannerTitle, "banner title");
            Assert.Equal("Rebuilds on your PC, ~10\u201330 min", s.BannerText, "banner text");
            Assert.Equal("Update", s.BannerButton, "banner button");
            Assert.Equal(MainAction.Update, s.BannerAction, "banner action");
            Assert.Equal(MainAction.Play, s.Main, "play stays main");
            Assert.Equal("\u25b6 Play 1.0.0", s.MainLabel, "label names the installed version");
        }

        public static void View_AppUpdateBanner()
        {
            ViewInput v = In(Man("1.0.0"), Rec("1.0.0"));
            v.Input.Manifest.App.Version = "1.1.0";
            v.Plan = StartupPlan.Build(v.Input);
            ViewState s = ViewState.From(v);
            Assert.Equal(BannerKind.Info, s.Banner, "info banner");
            Assert.Equal("A new installer is available", s.BannerTitle, "title");
            Assert.Equal("Update now", s.BannerButton, "button");
        }

        public static void View_ProblemMissingContent()
        {
            ViewInput v = In(Man("1.0.0"), null);
            v.ProblemTitle = "Missing game content";
            v.Problems = new List<string> { "Install these DiRT Rally 2.0 locations in Steam: Monte Carlo, Scotland" };
            ViewState s = ViewState.From(v);
            Assert.Equal(BannerKind.Error, s.Banner, "error banner");
            Assert.Equal("Missing game content", s.BannerTitle, "title");
            Assert.Equal("Install these DiRT Rally 2.0 locations in Steam: Monte Carlo, Scotland", s.BannerText, "text");
            Assert.True(!s.MainEnabled, "install disabled");
            Assert.True(s.ShowCheckAgain && s.ShowSupportZipButton, "check again and support zip");
        }

        public static void View_PlanWarningsBecomeErrorBanner()
        {
            ViewInput v = In(Man("1.0.0"), null);
            v.Input.HasDr2 = false;
            v.Plan = StartupPlan.Build(v.Input);
            ViewState s = ViewState.From(v);
            Assert.Equal(BannerKind.Error, s.Banner, "error banner");
            Assert.Equal("Something needs your attention", s.BannerTitle, "title");
            Assert.True(s.BannerText.Contains("DiRT Rally 2.0 was not found"), "text: " + s.BannerText);
        }

        public static void View_OfflineInstalledKeepsPlay()
        {
            ViewInput v = In(null, Rec("1.0.0"));
            ViewState s = ViewState.From(v);
            Assert.Equal(MainAction.Play, s.Main, "play");
            Assert.True(s.MainEnabled, "play enabled offline");
            Assert.Equal(BannerKind.Warning, s.Banner, "warning banner");
            Assert.True(s.BannerText.Contains("GitHub"), "names GitHub: " + s.BannerText);
            Assert.True(!s.ShowRepair, "repair needs the connection");
            Assert.True(s.ShowUninstall, "uninstall works offline");
        }

        public static void View_OfflineNotInstalled()
        {
            ViewState s = ViewState.From(In(null, null));
            Assert.Equal(MainAction.Install, s.Main, "install");
            Assert.True(!s.MainEnabled, "install disabled offline");
            Assert.Equal(BannerKind.Warning, s.Banner, "warning banner");
            Assert.True(s.ShowCheckAgain, "check again");
        }

        public static void View_Details()
        {
            ViewInput v = In(Man("1.0.0"), Rec("1.0.0"));
            v.Screen = Screen.Details;
            v.InstalledSize = "3.1 GB";
            v.Verified = true;
            ViewState s = ViewState.From(v);
            Assert.True(s.CompactHeader, "compact header");
            Assert.Equal("Details", s.HeaderTitle, "title");
            Assert.Equal("1.0.0 \u00b7 3.1 GB", s.VersionLine, "version line");
            Assert.Equal("Build verified \u2713", s.BuildLine, "verified");
            Assert.True(!s.BuildLineWarning, "no warning");
            v.Verified = false;
            s = ViewState.From(v);
            Assert.Equal("Unverified build", s.BuildLine, "unverified");
            Assert.True(s.BuildLineWarning, "warning");
        }

        // Final review fixes

        public static void View_CheckingState()
        {
            ViewInput v = In(Man("1.0.0"), null);
            v.Input.HasDr1 = false;
            v.Input.HasDr2 = false;
            v.Plan = StartupPlan.Build(v.Input);
            v.Checking = true;
            ViewState s = ViewState.From(v);
            Assert.Equal(BannerKind.None, s.Banner, "no banner while checking");
            Assert.Equal("Checking…", s.MainLabel, "label");
            Assert.True(!s.MainEnabled, "main disabled while checking");
            Assert.Equal("Looking for your games…", s.GamesLine, "games line");
            Assert.True(!s.ShowCheckAgain && !s.ShowRepair && !s.ShowUninstall, "no actions while checking");
        }

        public static void View_CancelOnlyWhenAllowed()
        {
            ViewInput v = In(Man("1.0.0"), null);
            v.Operation = "install";
            v.CancelAllowed = true;
            Assert.True(ViewState.From(v).MainEnabled, "cancel enabled during the build");
            v.CancelAllowed = false;
            ViewState s = ViewState.From(v);
            Assert.Equal(MainAction.Cancel, s.Main, "still the cancel button");
            Assert.True(!s.MainEnabled, "cancel disabled when it cannot stop anything");
        }

        public static void View_VerifiedOnlyAgainstSameVersion()
        {
            Manifest m = Man("1.0.0");
            m.Mod.StageSha256 = new string('A', 64);
            m.Mod.FrontendSha256 = new string('C', 64);
            InstallRecord r = new InstallRecord();
            r.ModVersion = "1.0.0";
            OwnedFile a = new OwnedFile(); a.Path = Poc + @"\pikes\usa__pikes_peak.nefs"; a.Sha256 = new string('A', 64); r.Files.Add(a);
            OwnedFile b = new OwnedFile(); b.Path = Poc + @"\pikes_frontend.nefs"; b.Sha256 = new string('C', 64); r.Files.Add(b);
            m.Mod.GravelSha256 = new string('E', 64);
            Assert.True(!ViewState.IsVerified(r, m), "same version, gravel overlay missing: unverified");
            OwnedFile g = new OwnedFile(); g.Path = Poc + @"\pikes\usa__pikes_peak_gravel.nefs"; g.Sha256 = new string('E', 64); r.Files.Add(g);
            Assert.True(ViewState.IsVerified(r, m), "same version, same hashes");
            g.Sha256 = new string('F', 64);
            Assert.True(!ViewState.IsVerified(r, m), "same version, different gravel overlay: unverified");
            g.Sha256 = new string('E', 64);
            m.Mod.Version = "1.1.0";
            m.Mod.StageSha256 = new string('D', 64);
            Assert.True(ViewState.IsVerified(r, m), "a newer release says nothing about the installed build");
            m.Mod.Version = "1.0.0";
            Assert.True(!ViewState.IsVerified(r, m), "same version, different hash: unverified");
            Assert.True(ViewState.IsVerified(r, null), "offline: shown as verified");
            Assert.True(!ViewState.IsVerified(null, m), "nothing installed");
        }

        public static void Window_HeightFitsWorkArea()
        {
            Assert.Equal(620.0, ViewState.WindowHeight(1040), "full height on a tall screen");
            Assert.Equal(560.0, ViewState.WindowHeight(569), "fits a 1080p screen at 175% (work area minus a margin)");
        }

        public static void Finish_OkWinsOverCancel()
        {
            InstallResult ok = new InstallResult();
            ok.Ok = true;
            Assert.Equal(FinishOutcome.Done, ViewState.Outcome(true, null, ok), "installed although Cancel was pressed late");
            InstallResult failed = new InstallResult();
            Assert.Equal(FinishOutcome.Stopped, ViewState.Outcome(true, null, failed), "stopped by the user");
            Assert.Equal(FinishOutcome.Stopped, ViewState.Outcome(true, new Exception("killed"), null), "stopped: the build died");
            Assert.Equal(FinishOutcome.Failed, ViewState.Outcome(false, new Exception("x"), null), "failed");
            failed.Problems = new List<Problem> { new Problem(ProblemCode.GameRunning, "Close DiRT Rally 2.0") };
            Assert.Equal(FinishOutcome.Problems, ViewState.Outcome(false, null, failed), "problems");
            Assert.Equal(FinishOutcome.NotFinished, ViewState.Outcome(false, null, new InstallResult()), "not finished");
        }

        public static void View_DetailsShortensLongPath()
        {
            string root = Path.GetPathRoot(Path.GetTempPath());   // a drive root without a literal drive letter
            string longPath = root + new string('a', 30) + @"\" + new string('b', 40) + @"\" + new string('c', 30) + @"\DiRT Rally 2.0";
            Assert.True(longPath.Length >= 110, "fixture is long");
            ViewInput v = In(Man("1.0.0"), Rec("1.0.0"));
            v.Screen = Screen.Details;
            v.Dr2Path = longPath;
            ViewState s = ViewState.From(v);
            Assert.True(s.Dr2Short.Length <= 48, "short: " + s.Dr2Short.Length);
            Assert.True(s.Dr2Short.StartsWith(longPath.Substring(0, 3)), "starts with drive and root: " + s.Dr2Short);
            Assert.True(s.Dr2Short.Contains("\u2026\\"), "has an ellipsis segment: " + s.Dr2Short);
            Assert.True(s.Dr2Short.EndsWith("DiRT Rally 2.0"), "ends with the folder: " + s.Dr2Short);
            Assert.Equal(longPath, s.Dr2Full, "full path kept for the tooltip");
            Assert.Equal(root + "Games", ViewState.ShortenPath(root + "Games", 48), "short paths unchanged");
        }
    }
}
