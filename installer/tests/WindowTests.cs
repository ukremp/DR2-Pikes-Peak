using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;

namespace PikesPeak
{
    // The window's decisions (StartupPlan, AppArgs, UserSettings, AppLog) and the start-up menu check's own log.
    public static class WindowTests
    {
        static readonly string Poc = Path.Combine(Path.GetTempPath(), @"pk_a\DR2\_pikes_peak_poc");

        static Manifest Man(string modVersion, string appVersion)
        {
            Manifest m = new Manifest();
            m.Schema = 1;
            m.Mod = new ModEntry();
            m.Mod.Version = modVersion;
            m.App = new AppEntry();
            m.App.Version = appVersion;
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

        static StartupInput Input(Manifest m, InstallRecord r)
        {
            StartupInput i = new StartupInput();
            i.Manifest = m;
            i.Record = r;
            i.Poc = Poc;
            i.HasDr1 = true;
            i.HasDr2 = true;
            i.AppVersion = "1.0.0";
            return i;
        }

        // ---- StartupPlan ----

        public static void Plan_FreshInstallOffersInstallOnly()
        {
            StartupPlan p = StartupPlan.Build(Input(Man("1.0.0", "1.0.0"), null));
            Assert.Equal("Not installed", p.Status, "status");
            Assert.Equal("Install", p.InstallLabel, "label");
            Assert.True(p.CanInstall, "install enabled");
            Assert.True(!p.CanPlay && !p.CanRepair && !p.CanUninstall, "nothing else without an install");
            Assert.True(p.RepairOffer == null && p.Notice == null && p.Warnings.Count == 0, "no offers or warnings");
        }

        public static void Plan_UpToDateInstallDisablesUpdate()
        {
            StartupPlan p = StartupPlan.Build(Input(Man("1.0.0", "1.0.0"), Rec("1.0.0")));
            Assert.Equal("Installed: version 1.0.0 (up to date)", p.Status, "status");
            Assert.Equal("Update", p.InstallLabel, "label");
            Assert.True(!p.CanInstall, "no update to install");
            Assert.True(p.CanPlay && p.CanRepair && p.CanUninstall, "play, repair, uninstall");
        }

        public static void Plan_NewerModOffersUpdate()
        {
            StartupPlan p = StartupPlan.Build(Input(Man("1.1.0", "1.0.0"), Rec("1.0.0")));
            Assert.True(p.UpdateAvailable && p.CanInstall, "update offered");
            Assert.True(p.Status.Contains("1.1.0"), "status names the new version");
        }

        public static void Plan_OfflineKeepsPlayAndNamesGitHub()
        {
            StartupInput i = Input(null, Rec("1.0.0"));
            i.ManifestError = "no connection";
            StartupPlan p = StartupPlan.Build(i);
            Assert.True(p.Offline, "offline");
            Assert.True(p.CanPlay, "Play still works");
            Assert.True(!p.CanInstall && !p.CanRepair, "install and repair need the manifest");
            Assert.True(p.CanUninstall, "uninstall does not need GitHub");
            Assert.True(p.Notice.Contains("GitHub") && p.Notice.Contains("no connection"), "message names GitHub and the reason");
            Assert.True(p.Installed, "the install is still shown");
        }

        public static void Plan_StaleMenusOfferRepairOnlyWhenInstalled()
        {
            StartupInput i = Input(Man("1.0.0", "1.0.0"), Rec("1.0.0"));
            i.MenusStale = true;
            StartupPlan p = StartupPlan.Build(i);
            Assert.True(p.RepairOffer != null, "Repair offered");
            Assert.True(p.RepairOffer.Contains("menu folder"), "the offer says what Repair replaces");
            i.MenusStale = false;
            Assert.True(StartupPlan.Build(i).RepairOffer == null, "current menus: no offer");
            i.MenusStale = true;
            i.Record = null;
            Assert.True(StartupPlan.Build(i).RepairOffer == null, "nothing installed: no offer");
        }

        public static void Plan_FailedMenuCheckIsAWarningNotAnOffer()
        {
            StartupInput i = Input(Man("1.0.0", "1.0.0"), Rec("1.0.0"));
            i.MenusError = "boom";
            StartupPlan p = StartupPlan.Build(i);
            Assert.True(p.RepairOffer == null, "no offer");
            Assert.Equal(1, p.Warnings.Count, "one warning");
            Assert.True(p.Warnings[0].Contains("boom"), "with the reason");
        }

        public static void Plan_RecordForAnotherFolderIsNotAnInstall()
        {
            StartupInput i = Input(Man("1.0.0", "1.0.0"), Rec("1.0.0"));
            i.Poc = Path.Combine(Path.GetTempPath(), @"pk_b\DR2\_pikes_peak_poc");
            StartupPlan p = StartupPlan.Build(i);
            Assert.True(!p.Installed && !p.CanPlay, "a record of another target does not count");
            Assert.Equal("Install", p.InstallLabel, "label");
        }

        public static void Plan_MissingGamesDisableInstallAndWarn()
        {
            StartupInput i = Input(Man("1.0.0", "1.0.0"), null);
            i.HasDr2 = false;
            i.HasDr1 = false;
            StartupPlan p = StartupPlan.Build(i);
            Assert.True(!p.CanInstall, "no DR2: no install");
            Assert.Equal(2, p.Warnings.Count, "both named");
        }

        public static void Plan_AppUpdateNeedsNewerVersionUrlAndHash()
        {
            Assert.True(StartupPlan.Build(Input(Man("1.0.0", "1.0.1"), null)).AppUpdateAvailable, "newer app");
            Assert.True(!StartupPlan.Build(Input(Man("1.0.0", "1.0.0"), null)).AppUpdateAvailable, "same app");
            Assert.True(!StartupPlan.Build(Input(Man("1.0.0", "0.9.0"), null)).AppUpdateAvailable, "older app");
            Manifest m = Man("1.0.0", "2.0.0");
            m.App.Url = null;
            Assert.True(!StartupPlan.Build(Input(m, null)).AppUpdateAvailable, "no url");
            Assert.True(!StartupPlan.Build(Input(Man("1.0.0", "x.y"), null)).AppUpdateAvailable, "unparsable version");
        }

        // ---- AppArgs ----

        public static void Args_ParsesSwitches()
        {
            AppArgs a = AppArgs.Parse(new string[] { "--manifest", "m.json", "--dev-target", "t", "--repair", "--elevated", "--dev-python", "p.exe" });
            Assert.Equal("m.json", a.ManifestPath, "manifest");
            Assert.Equal("t", a.DevTarget, "dev target");
            Assert.Equal("repair", a.Action, "action");
            Assert.True(a.Elevated, "elevated");
            AppArgs none = AppArgs.Parse(new string[0]);
            Assert.True(none.Action == null && !none.Elevated && none.ManifestPath == null, "defaults");
            Assert.Throws<ArgumentException>(delegate { AppArgs.Parse(new string[] { "--manifest" }); });
        }

        public static void Args_RelaunchKeepsSwitchesAndAddsActionAndElevated()
        {
            string line = AppArgs.RelaunchLine(new string[] { "--manifest", @"my files\m.json", "--install", "--dev-target", "t" }, "update");
            Assert.Equal("--manifest \"my files\\m.json\" --dev-target t --update --elevated", line, "line");
            string again = AppArgs.RelaunchLine(new string[] { "--update", "--elevated" }, "repair");
            Assert.Equal("--repair --elevated", again, "an elevated copy's own action is replaced, never doubled");
        }

        public static void Args_ParsesFoldersAndState()
        {
            AppArgs a = AppArgs.Parse(new string[] { "--dr1", "a", "--dr2", "b", "--target", "c", "--state", "d" });
            Assert.Equal("a", a.Dr1, "dr1");
            Assert.Equal("b", a.Dr2, "dr2");
            Assert.Equal("c", a.Target, "target");
            Assert.Equal("d", a.State, "state");
            Assert.Throws<ArgumentException>(delegate { AppArgs.Parse(new string[] { "--state" }); });
        }

        public static void Args_RelaunchCarriesFoldersTargetAndState()
        {
            string line = AppArgs.RelaunchLine(new string[] { "--dr2", "old", "--state", "old", "--install" }, "uninstall",
                "d one", "d two", "tgt", "st ate");
            Assert.Equal("--uninstall --elevated --dr1 \"d one\" --dr2 \"d two\" --target tgt --state \"st ate\"", line,
                "old values replaced, all four passed, quoted");
            AppArgs back = AppArgs.Parse(SplitLine(line));
            Assert.Equal("d two", back.Dr2, "the elevated copy reads them back");
            Assert.Equal("st ate", back.State, "state");
        }

        // A minimal inverse of RelaunchLine's quoting (no escapes inside the values used here).
        static string[] SplitLine(string line)
        {
            List<string> r = new List<string>();
            System.Text.StringBuilder cur = new System.Text.StringBuilder();
            bool q = false;
            foreach (char c in line)
            {
                if (c == '"') q = !q;
                else if (c == ' ' && !q) { if (cur.Length > 0) { r.Add(cur.ToString()); cur.Length = 0; } }
                else cur.Append(c);
            }
            if (cur.Length > 0) r.Add(cur.ToString());
            return r.ToArray();
        }

        public static void Args_ApplyToUsesExactlyTheGivenSettings()
        {
            string dir = InstallTests.TempDir();
            try
            {
                string state = Path.Combine(dir, "other state");
                string target = Path.Combine(dir, "target");
                Directory.CreateDirectory(target);
                Settings s = new Settings();
                s.Dr2 = "found2";
                s.Dr1 = "found1";
                s.Target = "found2";
                s.StateDir = null;
                AppArgs a = AppArgs.Parse(new string[] { "--dr1", "chosen1", "--dr2", "chosen2", "--target", target, "--state", state });
                a.ApplyTo(s);
                Assert.Equal("chosen1", s.Dr1, "dr1");
                Assert.Equal("chosen2", s.Dr2, "dr2");
                Assert.Equal(target, s.Target, "target");
                Assert.Equal(state, s.State, "state folder");
                // the record of that state folder is the one the plan sees
                InstallRecord rec = new InstallRecord();
                rec.ModVersion = "1.0.0";
                OwnedFile f = new OwnedFile();
                f.Path = Path.Combine(s.Poc, "x.txt");
                f.Sha256 = new string('C', 64);
                rec.Files.Add(f);
                OwnedFiles.Save(s.InstalledJson, rec);
                StartupInput i = Input(Man("1.0.0", "1.0.0"), StagedInstall.LoadRecord(s, null));
                i.Poc = s.Poc;
                Assert.True(StartupPlan.Build(i).Installed, "a plan built with the explicit state folder sees its record");
                Settings plain = new Settings();
                plain.Target = target;
                plain.StateDir = Path.Combine(dir, "elsewhere");
                Assert.True(StagedInstall.LoadRecord(plain, null) == null, "another state folder has no record");
            }
            finally { InstallTests.Cleanup(dir); }
        }

        static UserSettings Chosen(string dr1, string dr2)
        {
            UserSettings u = new UserSettings();
            u.Dr1 = dr1;
            u.Dr2 = dr2;
            return u;
        }

        public static void Resolve_ExplicitSwitchesWinOverFoundAndSavedFolders()
        {
            string dir = InstallTests.TempDir();
            try
            {
                string savedDr1 = Path.Combine(dir, "saved1"), savedDr2 = Path.Combine(dir, "saved2");
                Directory.CreateDirectory(savedDr1);
                Directory.CreateDirectory(savedDr2);
                string state = Path.Combine(dir, "passed state");
                string asked = null;
                UserSettings user;
                Settings s = StartupSettings.Resolve(
                    new string[] { "--state", state, "--dr1", "A", "--dr2", "B", "--target", "T", "--update", "--elevated" },
                    delegate(int id) { return "found" + id; },
                    delegate(string st) { asked = st; return Chosen(savedDr1, savedDr2); }, out user);
                Assert.Equal(state, asked, "the user settings are read from the passed state folder");
                Assert.Equal(state, s.State, "state");
                Assert.Equal("A", s.Dr1, "dr1");
                Assert.Equal("B", s.Dr2, "dr2");
                Assert.Equal("T", s.Target, "target");
            }
            finally { InstallTests.Cleanup(dir); }
        }

        // A source file with its comments removed, so a pin cannot be satisfied by a comment.
        static string Source(string rel)
        {
            string text = File.ReadAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"..\src\" + rel), System.Text.Encoding.UTF8);
            text = System.Text.RegularExpressions.Regex.Replace(text, @"/\*.*?\*/", "", System.Text.RegularExpressions.RegexOptions.Singleline);
            return System.Text.RegularExpressions.Regex.Replace(text, @"(?m)^\s*//.*$|(?<=[;{}),])\s*//.*$", "");
        }

        // ---- single instance ----

        static string MutexName()
        {
            return @"Local\PikesPeakInstallerTest-" + Guid.NewGuid().ToString("N");
        }

        // Runs body on its own thread (a mutex belongs to the thread that took it) and waits for it.
        static void OnThread(Action body)
        {
            Exception err = null;
            System.Threading.Thread t = new System.Threading.Thread(delegate()
            {
                try { body(); }
                catch (Exception e) { err = e; }
            });
            t.Start();
            t.Join();
            if (err != null) throw new AssertException("thread: " + err.Message);
        }

        public static void SingleInstance_SecondCopyIsRefused()
        {
            string name = MutexName();
            using (SingleInstance first = SingleInstance.Acquire(name, 0))
            {
                Assert.True(first != null, "the first copy runs");
                bool secondGot = true;
                OnThread(delegate
                {
                    SingleInstance second = SingleInstance.Acquire(name, 0);
                    secondGot = second != null;
                    if (second != null) second.Dispose();
                });
                Assert.True(!secondGot, "a second copy is refused while the first runs");
            }
            bool later = false;
            OnThread(delegate
            {
                using (SingleInstance again = SingleInstance.Acquire(name, 0)) later = again != null;
            });
            Assert.True(later, "after the first copy ends another may run");
            Assert.True(SingleInstance.RunningMessage.Contains("already running"), "the message: " + SingleInstance.RunningMessage);
        }

        // The elevated copy (or the copy a self-update starts) overlaps the copy that started it, which ends right
        // after: it waits for the hand-over instead of refusing.
        public static void SingleInstance_ElevatedCopyWaitsForTheHandOver()
        {
            Assert.Equal(0, SingleInstance.WaitMs(new string[0]), "a plain start does not wait");
            Assert.Equal(0, SingleInstance.WaitMs(new string[] { "--install", "--manifest", "m.json" }), "the headless install does not wait");
            Assert.True(SingleInstance.WaitMs(new string[] { "--uninstall", "--elevated" }) >= 10000, "the elevated copy waits");
            Assert.True(SingleInstance.WaitMs(new string[] { SingleInstance.HandOverSwitch }) >= 10000, "the self-updated copy waits");
            string name = MutexName();
            System.Threading.ManualResetEvent held = new System.Threading.ManualResetEvent(false);
            System.Threading.Thread starter = new System.Threading.Thread(delegate()
            {
                using (SingleInstance s = SingleInstance.Acquire(name, 0))
                {
                    held.Set();
                    System.Threading.Thread.Sleep(400);   // the starting copy closes its window, then ends
                }
            });
            starter.Start();
            held.WaitOne();
            Stopwatch sw = Stopwatch.StartNew();
            using (SingleInstance elevated = SingleInstance.Acquire(name, SingleInstance.WaitMs(new string[] { "--install", "--elevated" })))
            {
                Assert.True(elevated != null, "the elevated copy gets it once the starter ends");
                Assert.True(sw.ElapsedMilliseconds >= 200, "and it waited for the hand-over: " + sw.ElapsedMilliseconds);
            }
            starter.Join();
        }

        // A copy that was killed leaves an abandoned mutex: the next copy runs.
        public static void SingleInstance_AbandonedIsTakenOver()
        {
            string name = MutexName();
            OnThread(delegate { SingleInstance.Acquire(name, 0); });   // the thread ends without releasing it
            using (SingleInstance next = SingleInstance.Acquire(name, 0))
                Assert.True(next != null, "an abandoned guard is taken over");
        }

        public static void Pin_ProgramRunsOneCopy()
        {
            string prog = Source("Program.cs");
            Assert.True(prog.Contains("SingleInstance.Acquire(SingleInstance.Name, SingleInstance.WaitMs(args))"), "Main takes the guard");
            Assert.True(prog.Contains("SingleInstance.RunningMessage"), "and says why a second copy stops");
            string upd = Source(@"Core\SelfUpdater.cs");
            Assert.True(upd.Contains("SingleInstance.HandOverSwitch"), "the self-updated copy is started as a hand-over");
        }

        // The window shows the texts Core decides (tested in InstallTests and MaintenanceTests).
        public static void Pin_WindowUsesCoreTexts()
        {
            string form = Source(@"Ui\MainWindow.cs");
            Assert.True(form.Contains("Precheck.ConfirmText("), "the install confirm text comes from Precheck");
            Assert.True(!form.Contains("Mod.DiskBytes"), "the window computes no disk figure of its own");
            Assert.True(form.Contains("Maintenance.UninstallMessage("), "the uninstall summary comes from Maintenance");
        }

        // The new window decides what to show only through ViewState, applied in one place.
        public static void Window_UsesViewState()
        {
            string w = Source(@"Ui\MainWindow.cs");
            Assert.True(w.Contains("ViewState.From("), "MainWindow builds a ViewState");
            Assert.True(w.Contains("void Apply(ViewState"), "and applies it in Apply(ViewState)");
            Assert.True(w.Contains("new ProgressEstimate("), "progress comes from ProgressEstimate");
        }

        public static void Window_CloseDuringBuildAsksFirst()
        {
            string w = Source(@"Ui\MainWindow.cs");
            Assert.True(w.Contains(".Closing +="), "MainWindow handles Closing");
            Assert.True(w.Contains("\"Stop and close\", \"Keep building\" }, 1, 1"), "the close question defaults to keeping the build");
        }

        public static void Window_NoMessageBox()
        {
            string src = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"..\src");
            foreach (string f in Directory.GetFiles(src, "*.cs", SearchOption.AllDirectories))
            {
                string rel = f.Substring(src.Length + 1);
                Assert.True(!Source(rel).Contains("MessageBox.Show("), rel + " uses the dark Dialog, not MessageBox");
            }
            Assert.True(!File.Exists(Path.Combine(src, "MainForm.cs")), "the Windows Forms window is gone");
        }

        public static void Program_StartsWpf()
        {
            string prog = Source("Program.cs");
            Assert.True(prog.Contains("new MainWindow(") && prog.Contains("new System.Windows.Application("), "Program runs the WPF window");
            Assert.True(!prog.Contains("MainForm"), "no Windows Forms window");
        }

        // The window and the headless install decide through ActionGate (tested above); they must not probe on their own.
        public static void Pin_WindowAndHeadlessGoThroughTheGate()
        {
            string form = Source(@"Ui\MainWindow.cs");
            Assert.True(form.Contains("ActionGate.Check("), "the window decides through ActionGate.Check");
            Assert.True(!form.Contains("Elevation.CanWrite("), "the window never calls Elevation.CanWrite itself");
            string prog = Source("Program.cs");
            Assert.True(prog.Contains("StartupSettings.Headless("), "Program uses StartupSettings.Headless");
            Assert.True(prog.Contains("HeadlessInstall.Run("), "Program uses HeadlessInstall.Run");
            Assert.True(!prog.Contains("Settings.FromArgs(") && !prog.Contains("Elevation.CanWrite("), "Program has no settings or probe of its own");
            string head = Source(@"Core\HeadlessInstall.cs");
            Assert.True(head.Contains("ActionGate.Check(") && !head.Contains("Precheck.Run("), "HeadlessInstall decides through ActionGate");
        }

        public static void Headless_HonoursStateFoldersAndTarget()
        {
            Func<int, string> find = delegate(int id) { return "found" + id; };
            Settings s = StartupSettings.Headless(new string[] { "--install", "--state", "st", "--dr1", "A", "--dr2", "B",
                "--dev-target", "T", "--dev-package", "p.zip", "--dev-python", "py.exe" }, find);
            Assert.Equal("st", s.StateDir, "state");
            Assert.Equal("A", s.Dr1, "dr1");
            Assert.Equal("B", s.Dr2, "dr2");
            Assert.Equal("T", s.Target, "dev target");
            Assert.Equal("p.zip", s.DevPackage, "dev package");
            Assert.Equal("py.exe", s.DevPython, "dev python");
            s = StartupSettings.Headless(new string[] { "--install", "--dr2", "B" }, find);
            Assert.Equal("B", s.Target, "a passed DR2 is the target when no target is given");
            Assert.Equal("found310560", s.Dr1, "dr1 as found");
            Assert.True(s.StateDir == null, "default state folder");
            s = StartupSettings.Headless(new string[] { "--install", "--dr2", "B", "--target", "T2" }, find);
            Assert.Equal("T2", s.Target, "--target wins");
        }

        public static void Resolve_WithoutSwitchesKeepsFoundThenSaved()
        {
            string dir = InstallTests.TempDir();
            try
            {
                string saved2 = Path.Combine(dir, "saved2");
                Directory.CreateDirectory(saved2);
                UserSettings user;
                Settings s = StartupSettings.Resolve(new string[0], delegate(int id) { return "found" + id; },
                    delegate(string st) { return Chosen(null, saved2); }, out user);
                Assert.Equal("found310560", s.Dr1, "dr1 as found");
                Assert.Equal(saved2, s.Dr2, "the saved DR2 choice replaces the found one");
                Assert.Equal(saved2, s.Target, "and is the target");
                Assert.Equal(Settings.DefaultStateDir(), s.State, "default state folder");
                s = StartupSettings.Resolve(new string[] { "--dev-target", "dev" }, delegate(int id) { return "found" + id; },
                    delegate(string st) { return Chosen(null, saved2); }, out user);
                Assert.Equal("dev", s.Target, "--dev-target still wins over the saved DR2 for the target");
            }
            finally { InstallTests.Cleanup(dir); }
        }

        public static void Uninstall_WorksWithoutManifestUsingTheRecordedPluginHash()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            try
            {
                InstallTests.FirstInstall(e);
                InstallRecord r = OwnedFiles.Load(e.Installed);
                Assert.True(File.Exists(e.Dll), "dll installed");
                List<string> kept = Maintenance.Uninstall(e.S, r, null);
                Assert.Equal(0, kept.Count, "nothing kept: " + string.Join("; ", kept.ToArray()));
                Assert.True(!File.Exists(e.Dll), "the recorded plugin is removed without a manifest");
                Assert.True(!Directory.Exists(e.Poc), "install folder removed");
            }
            finally { InstallTests.Cleanup(e.Root); }
        }

        public static void Uninstall_WithoutManifestKeepsAChangedDll()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            try
            {
                InstallTests.FirstInstall(e);
                InstallRecord r = OwnedFiles.Load(e.Installed);
                File.WriteAllText(e.Dll, "another mod's dll");
                List<string> kept = Maintenance.Uninstall(e.S, r, null);
                Assert.True(File.Exists(e.Dll), "a dll that is not the recorded one stays");
                Assert.True(kept.Exists(delegate(string k) { return k.StartsWith(e.Dll); }), "and is reported");
            }
            finally { InstallTests.Cleanup(e.Root); }
        }

        // ---- UserSettings and AppLog ----

        public static void UserSettings_RoundTripsAndTolerates()
        {
            string dir = InstallTests.TempDir();
            try
            {
                string state = Path.Combine(dir, "state");
                Assert.True(UserSettings.Load(state).Dr2 == null, "no file: nothing chosen");
                UserSettings u = new UserSettings();
                u.Dr2 = @"Games\DiRT Rally 2.0";
                Assert.True(u.Save(state), "saved");
                UserSettings back = UserSettings.Load(state);
                Assert.Equal(u.Dr2, back.Dr2, "dr2");
                Assert.True(back.Dr1 == null, "dr1 stays unset");
                File.WriteAllText(UserSettings.PathIn(state), "{ not json");
                Assert.True(UserSettings.Load(state).Dr2 == null, "a broken file counts as nothing chosen");
            }
            finally { InstallTests.Cleanup(dir); }
        }

        public static void AppLog_AppendsAndNeverThrows()
        {
            string dir = InstallTests.TempDir();
            try
            {
                string state = Path.Combine(dir, "state");
                AppLog.Write(state, "first");
                AppLog.Write(state, "second");
                string[] lines = File.ReadAllLines(Path.Combine(state, "app.log"), Encoding.UTF8);
                Assert.Equal(2, lines.Length, "two lines");
                Assert.True(lines[1].EndsWith("second"), "in order");
                string blocker = Path.Combine(dir, "blocker");
                File.WriteAllText(blocker, "a file where a folder is needed");
                AppLog.Write(Path.Combine(blocker, "sub"), "unwritable"); // must not throw
            }
            finally { InstallTests.Cleanup(dir); }
        }

        // ---- the menu check keeps build.log ----

        public static void MenusStale_UsesItsOwnLogAndKeepsBuildLog()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            try
            {
                Directory.CreateDirectory(Path.Combine(e.Poc, "source"));
                File.WriteAllText(Path.Combine(e.Poc, @"source\build_all.py"), "MENUS stale\n", new UTF8Encoding(false));
                e.S.DevPython = System.Reflection.Assembly.GetExecutingAssembly().Location; // Tests.exe plays python.exe
                Directory.CreateDirectory(e.S.StateDir);
                string buildLog = Path.Combine(e.S.StateDir, "build.log");
                File.WriteAllText(buildLog, "the failed install's evidence");
                InstallOptions o = new InstallOptions(); // default runner: the real BuildRunner
                Assert.True(Maintenance.MenusStale(e.S, e.M, o), "stale verdict read through the real runner");
                Assert.Equal("the failed install's evidence", File.ReadAllText(buildLog), "build.log is not overwritten");
                string check = Path.Combine(e.S.StateDir, "menus-check.log");
                Assert.True(File.Exists(check), "the check logs to menus-check.log");
                Assert.True(File.ReadAllText(check).Contains("MENUS stale"), "with the build_all output");
            }
            finally { InstallTests.Cleanup(e.Root); }
        }
    }
}
