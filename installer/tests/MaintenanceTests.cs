using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Text;

namespace PikesPeak
{
    // Stands in for build_all.py's --check-menus and --steps menus.
    public class MenuRunner : IBuildRunner
    {
        public string Verdict = "ok";   // the --check-menus answer: ok | stale | (empty = no answer)
        public int Exit;
        public string Menus = "menus v2";
        public List<string> Extras = new List<string>();
        public string SeenPoc, SeenRoot;

        public int Run(string python, string poc, Settings s, string root, Action<BuildEvent> onEvent)
        {
            return Run(python, poc, s, root, null, onEvent);
        }

        public int Run(string python, string poc, Settings s, string root, IList<string> extra, Action<BuildEvent> onEvent)
        {
            SeenPoc = poc;
            SeenRoot = root;
            if (extra != null) Extras.AddRange(extra);
            if (extra != null && extra.Contains("--check-menus"))
            {
                if (Exit != 0) { onEvent(BuildRunner.ParseLine("RESULT fail " + Exit + " check broke")); return Exit; }
                if (Verdict.Length > 0) onEvent(BuildRunner.ParseLine("MENUS " + Verdict));
                return 0;
            }
            if (Exit != 0)
            {
                Directory.CreateDirectory(Path.Combine(root, "menu"));
                File.WriteAllText(Path.Combine(root, @"menu\screens.bin"), "half");
                onEvent(BuildRunner.ParseLine("RESULT fail " + Exit + " menus broke"));
                return Exit;
            }
            Directory.CreateDirectory(Path.Combine(root, "menu"));
            foreach (string f in new string[] { "screens.bin", "states.bin", "flow.bin", "replace.txt" })
                File.WriteAllText(Path.Combine(root, "menu", f), f + " " + Menus);
            onEvent(BuildRunner.ParseLine("RESULT ok 3"));
            return 0;
        }
    }

    public static class MaintenanceTests
    {
        static InstallRecord RecordOf(InstallTests.Env e)
        {
            InstallRecord r = OwnedFiles.Load(e.Installed);
            Assert.True(r != null, "installed.json exists");
            return r;
        }

        static bool KeptHas(List<string> kept, string path)
        {
            foreach (string k in kept) if (k.StartsWith(path, StringComparison.OrdinalIgnoreCase)) return true;
            return false;
        }

        static OwnedFile Find(InstallRecord r, string path)
        {
            foreach (OwnedFile f in r.Files)
                if (string.Equals(Path.GetFullPath(f.Path), Path.GetFullPath(path), StringComparison.OrdinalIgnoreCase)) return f;
            return null;
        }

        // ---- Play ----

        public static void Play_StartsSteamUri()
        {
            List<string> seen = new List<string>();
            Maintenance.Play(delegate(string uri) { seen.Add(uri); });
            Assert.Equal(1, seen.Count, "launcher called once");
            Assert.Equal("steam://rungameid/690790", seen[0], "the Steam URI of DiRT Rally 2.0");
        }

        // ---- Update ----

        static Manifest ManifestAt(string version)
        {
            Manifest m = new Manifest();
            m.Mod = new ModEntry();
            m.Mod.Version = version;
            return m;
        }

        static InstallRecord RecordAt(string version)
        {
            InstallRecord r = new InstallRecord();
            r.ModVersion = version;
            return r;
        }

        public static void Update_VersionCompare()
        {
            Assert.True(Maintenance.UpdateAvailable(RecordAt("1.9.0"), ManifestAt("1.10.0")), "1.10.0 is newer than 1.9.0");
            Assert.True(!Maintenance.UpdateAvailable(RecordAt("1.10.0"), ManifestAt("1.9.0")), "1.9.0 is not newer than 1.10.0");
            Assert.True(!Maintenance.UpdateAvailable(RecordAt("1.2.0"), ManifestAt("1.2.0")), "equal versions offer nothing");
            Assert.True(!Maintenance.UpdateAvailable(null, ManifestAt("1.0.0")), "no record offers nothing");
        }

        public static void Update_UnparsableOffersNothing()
        {
            List<string> log = new List<string>();
            Action<string> l = delegate(string x) { log.Add(x); };
            Assert.True(!Maintenance.UpdateAvailable(RecordAt("1.0.0"), ManifestAt("soon"), l), "bad manifest version");
            Assert.True(!Maintenance.UpdateAvailable(RecordAt("beta"), ManifestAt("2.0.0"), l), "bad installed version");
            Assert.Equal(2, log.Count, "both are logged");
        }

        // ---- Uninstall ----

        public static void Uninstall_RemovesOwned()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            try
            {
                InstallTests.FirstInstall(e);
                Directory.CreateDirectory(Path.Combine(e.S.StateDir, "python"));
                File.WriteAllText(Path.Combine(e.S.StateDir, @"python\python.exe"), "runtime");
                Assert.True(File.Exists(e.Dll), "dll installed");
                List<string> kept = Maintenance.Uninstall(e.S, RecordOf(e), e.M);
                Assert.Equal(0, kept.Count, "nothing kept: " + string.Join("; ", kept.ToArray()));
                Assert.True(!Directory.Exists(e.Poc), "install folder removed");
                Assert.True(!File.Exists(e.Dll), "dll removed");
                Assert.True(!File.Exists(e.Installed), "installed.json removed");
                Assert.True(!Directory.Exists(Path.Combine(e.S.StateDir, "python")), "runtime removed");
                Assert.Equal(0, Directory.GetFileSystemEntries(e.S.Target).Length, "target is empty again");
            }
            finally { InstallTests.Cleanup(e.Root); }
        }

        public static void Uninstall_KeepsChangedAndForeign()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            try
            {
                InstallTests.FirstInstall(e);
                string changed = Path.Combine(e.Poc, @"menu\screens.bin");
                File.WriteAllText(changed, "screens the user edited");
                string extra = Path.Combine(e.Poc, @"menu\mine.txt");
                File.WriteAllText(extra, "the user's file");
                List<string> kept = Maintenance.Uninstall(e.S, RecordOf(e), e.M);
                Assert.True(File.Exists(changed), "changed file stays");
                Assert.True(File.Exists(extra), "foreign file stays");
                Assert.True(KeptHas(kept, changed), "changed file is listed");
                Assert.True(KeptHas(kept, extra), "foreign file is listed");
                foreach (string k in kept) Assert.True(k.IndexOf(':', 3) > 0, "each entry has a reason: " + k);
                Assert.True(Directory.Exists(Path.Combine(e.Poc, "menu")), "folder with a kept file stays");
                Assert.True(!File.Exists(Path.Combine(e.Poc, @"pikes\usa__pikes_peak.nefs")), "owned file removed");
                Assert.True(!Directory.Exists(Path.Combine(e.Poc, "pikes")), "empty folder removed");
                Assert.True(!File.Exists(e.Dll), "our dll removed");
                // The changed file is still the install's: the record keeps listing it (and nothing else), so the
                // folder stays this app's and a later Install may reuse it.
                InstallRecord left = OwnedFiles.Load(e.Installed);
                Assert.True(left != null, "installed.json is rewritten, not deleted, while a recorded file remains");
                Assert.Equal(1, left.Files.Count, "it lists only the file still there");
                Assert.True(Find(left, changed) != null, "the changed file");
                string why;
                Assert.True(StagedInstall.FolderIsOurs(e.S, out why), "the folder is still this app's: " + why);
            }
            finally { InstallTests.Cleanup(e.Root); }
        }

        public static void Uninstall_KeepsForeignXinput()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            try
            {
                InstallTests.FirstInstall(e);
                File.WriteAllText(e.Dll, "MZ another mod's proxy dll");
                List<string> kept = Maintenance.Uninstall(e.S, RecordOf(e), e.M);
                Assert.True(File.Exists(e.Dll), "foreign dll stays");
                Assert.Equal("MZ another mod's proxy dll", File.ReadAllText(e.Dll), "foreign dll untouched");
                Assert.True(KeptHas(kept, e.Dll), "foreign dll is listed");
                Assert.True(!Directory.Exists(e.Poc), "the rest is removed");
                Assert.True(!File.Exists(e.Installed), "another mod's dll is not kept in the record");
            }
            finally { InstallTests.Cleanup(e.Root); }
        }

        public static void Uninstall_ConfinedToInstallFolder()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            try
            {
                InstallTests.FirstInstall(e);
                string outside = Path.Combine(e.Root, "outside.txt");
                File.WriteAllText(outside, "precious");
                string sibling = Path.Combine(e.S.Target, "sibling.txt");
                File.WriteAllText(sibling, "game file");
                InstallRecord r = RecordOf(e);
                OwnedFile a = new OwnedFile();
                a.Path = Path.Combine(e.Poc, @"..\..\outside.txt");
                a.Sha256 = Sha256File.Of(outside);
                OwnedFile b = new OwnedFile();
                b.Path = sibling;
                b.Sha256 = Sha256File.Of(sibling);
                r.Files.Add(a);
                r.Files.Add(b);
                List<string> kept = Maintenance.Uninstall(e.S, r, e.M);
                Assert.True(File.Exists(outside), "a .. path is not followed out of the folder");
                Assert.True(File.Exists(sibling), "a file outside the install folder is not deleted");
                Assert.True(KeptHas(kept, a.Path), ".. entry is reported");
                Assert.True(KeptHas(kept, sibling), "outside entry is reported");
                Assert.True(!Directory.Exists(e.Poc), "the owned files are still removed");
            }
            finally { InstallTests.Cleanup(e.Root); }
        }

        static bool MakeJunction(string link, string target)
        {
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo("cmd.exe", "/c mklink /J \"" + link + "\" \"" + target + "\"");
                psi.UseShellExecute = false;
                psi.CreateNoWindow = true;
                psi.RedirectStandardOutput = true;
                psi.RedirectStandardError = true;
                using (Process p = Process.Start(psi))
                {
                    p.StandardOutput.ReadToEnd();
                    p.StandardError.ReadToEnd();
                    p.WaitForExit();
                    return p.ExitCode == 0 && Directory.Exists(link);
                }
            }
            catch (Exception) { return false; }
        }

        public static void Uninstall_DoesNotFollowJunction()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            string linkA = null, linkB = null;
            try
            {
                InstallTests.FirstInstall(e);
                string victim = Path.Combine(e.Root, "victim");
                Directory.CreateDirectory(victim);
                string victimFile = Path.Combine(victim, "keep.txt");
                File.WriteAllText(victimFile, "outside data");
                linkA = Path.Combine(e.Poc, @"menu\linkA");
                linkB = Path.Combine(e.Poc, @"menu\linkB");
                if (!MakeJunction(linkA, victim) || !MakeJunction(linkB, victim))
                {
                    throw new AssertException("mklink /J could not create a junction; the link tests cannot run on this machine");
                }
                InstallRecord r = RecordOf(e);
                // A recorded file reached through a link: never deleted.
                OwnedFile through = new OwnedFile();
                through.Path = Path.Combine(linkA, "keep.txt");
                through.Sha256 = Sha256File.Of(victimFile);
                r.Files.Add(through);
                // A recorded link: removed as a link only.
                OwnedFile asLink = new OwnedFile();
                asLink.Path = linkB;
                asLink.Sha256 = "0";
                r.Files.Add(asLink);
                List<string> kept = Maintenance.Uninstall(e.S, r, e.M);
                Assert.True(File.Exists(victimFile), "the file behind a junction is untouched");
                Assert.True(Directory.Exists(victim), "the junction target is untouched");
                Assert.True(KeptHas(kept, through.Path), "a path through a link is reported");
                Assert.True(!Directory.Exists(linkB), "a recorded link is removed as a link");
                Assert.True(Directory.Exists(linkA), "an unrecorded link is kept, not followed");
                Assert.True(KeptHas(kept, linkA), "the unrecorded link is reported");
                Assert.True(Directory.Exists(e.Poc), "the folder with a link in it stays");
            }
            finally
            {
                try { if (linkA != null && Directory.Exists(linkA)) Directory.Delete(linkA); } catch (Exception) { }
                try { if (linkB != null && Directory.Exists(linkB)) Directory.Delete(linkB); } catch (Exception) { }
                InstallTests.Cleanup(e.Root);
            }
        }

        // ---- Uninstall: only its own folder, and the game stock after play ----

        // Without a record of this target, Uninstall changes nothing in a _pikes_peak_poc it finds there.
        public static void Uninstall_NoRecordTouchesNothing()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            try
            {
                string empty = Path.Combine(e.Poc, @"work\empty_dev_folder");
                Directory.CreateDirectory(empty);
                string ini = Path.Combine(e.Poc, "pikes_plugin.ini");
                File.WriteAllText(ini, "[pikes]\nowner=1\n");
                string log = Path.Combine(e.Poc, "plugin.log");
                File.WriteAllText(log, "owner's log");
                string next = Path.Combine(e.Poc, @"work\next");
                Directory.CreateDirectory(next);
                File.WriteAllText(Path.Combine(next, StagedInstall.MarkerName), "");
                Maintenance.Uninstall(e.S, null, null);
                Assert.True(Directory.Exists(empty), "an empty folder in a foreign _pikes_peak_poc stays");
                Assert.True(File.Exists(ini) && File.Exists(log), "its plugin files stay");
                Assert.True(Directory.Exists(next), "its work folder stays");
                // A record of another target does not make this folder ours either.
                InstallRecord other = new InstallRecord();
                other.ModVersion = "1.0.0";
                OwnedFile f = new OwnedFile();
                f.Path = Path.Combine(e.Root, @"elsewhere\_pikes_peak_poc\pikes_frontend.nefs");
                f.Sha256 = new string('A', 64);
                other.Files.Add(f);
                Maintenance.Uninstall(e.S, other, null);
                Assert.True(Directory.Exists(empty), "still there with a record of another target");
                Assert.True(File.Exists(ini) && File.Exists(log), "plugin files still there");
            }
            finally { InstallTests.Cleanup(e.Root); }
        }

        // After play the plugin has written plugin.log and rewritten pikes_plugin.ini: Uninstall still leaves the game
        // folder as it was before the install.
        public static void Uninstall_AfterPlayLeavesTheGameStock()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            try
            {
                InstallTests.FirstInstall(e);
                File.WriteAllText(Path.Combine(e.Poc, "plugin.log"), "pikes plugin E13 loaded\n");
                File.AppendAllText(Path.Combine(e.Poc, "pikes_plugin.ini"), "last_time_of_day=2\nlast_conditions=1\n");
                List<string> kept = Maintenance.Uninstall(e.S, RecordOf(e), e.M);
                Assert.Equal(0, kept.Count, "nothing kept: " + string.Join("; ", kept.ToArray()));
                Assert.True(!Directory.Exists(e.Poc), "install folder removed");
                Assert.True(!File.Exists(e.Dll), "dll removed");
                Assert.True(!File.Exists(e.Installed), "installed.json removed");
                Assert.Equal(0, Directory.GetFileSystemEntries(e.S.Target).Length, "target is empty again");
                Assert.True(Maintenance.UninstallMessage(e.S, kept).StartsWith("Pikes Peak was uninstalled."), "the plain message");
            }
            finally { InstallTests.Cleanup(e.Root); }
        }

        // The app's own staging (marked work\next, work\old) goes too.
        public static void Uninstall_RemovesOurStaging()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            try
            {
                InstallTests.FirstInstall(e);
                string next = Path.Combine(e.Poc, @"work\next");
                Directory.CreateDirectory(Path.Combine(next, "pikes"));
                File.WriteAllText(Path.Combine(next, StagedInstall.MarkerName), "");
                File.WriteAllText(Path.Combine(next, @"pikes\half.nefs"), "half");
                Directory.CreateDirectory(Path.Combine(e.Poc, @"work\old\menu"));
                File.WriteAllText(Path.Combine(e.Poc, @"work\old\menu\screens.bin"), "an earlier install's");
                List<string> kept = Maintenance.Uninstall(e.S, RecordOf(e), e.M);
                Assert.Equal(0, kept.Count, "nothing kept: " + string.Join("; ", kept.ToArray()));
                Assert.True(!Directory.Exists(e.Poc), "install folder removed with its staging");
            }
            finally { InstallTests.Cleanup(e.Root); }
        }

        static StartupPlan PlanFor(InstallTests.Env e)
        {
            StartupInput i = new StartupInput();
            i.Manifest = e.M;
            i.Record = StagedInstall.LoadRecord(e.S, null);
            i.Poc = e.Poc;
            i.HasDr1 = i.HasDr2 = true;
            i.AppVersion = "1.0.0";
            return StartupPlan.Build(i);
        }

        // A recorded file that cannot be deleted (in use) stays in the record: the app still shows the install, and
        // Uninstall can be run again once the file is free.
        public static void Uninstall_LockedFileKeepsTheRecord()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            FileStream stageLock = null, dllLock = null;
            try
            {
                InstallTests.FirstInstall(e);
                string stage = Path.Combine(e.Poc, @"pikes\usa__pikes_peak.nefs");
                stageLock = new FileStream(stage, FileMode.Open, FileAccess.Read, FileShare.None);
                dllLock = new FileStream(e.Dll, FileMode.Open, FileAccess.Read, FileShare.None);
                List<string> kept = Maintenance.Uninstall(e.S, RecordOf(e), e.M);
                Assert.True(KeptHas(kept, stage) && KeptHas(kept, e.Dll), "both are reported: " + string.Join("; ", kept.ToArray()));
                InstallRecord left = OwnedFiles.Load(e.Installed);
                Assert.True(left != null, "installed.json still exists");
                Assert.Equal(2, left.Files.Count, "it lists the two files still there");
                Assert.True(Find(left, stage) != null && Find(left, e.Dll) != null, "the archive and the dll");
                Assert.Equal("1.0.0", left.ModVersion, "the version is kept");
                StartupPlan p = PlanFor(e);
                Assert.True(p.Installed, "the app still shows the install: " + p.Status);
                Assert.True(p.CanUninstall, "Uninstall stays enabled");
                Assert.True(Maintenance.UninstallMessage(e.S, kept).Contains("Uninstall again"), "the message says to run it again");
                stageLock.Dispose(); stageLock = null;
                dllLock.Dispose(); dllLock = null;
                kept = Maintenance.Uninstall(e.S, RecordOf(e), e.M);
                Assert.Equal(0, kept.Count, "the second run removes the rest: " + string.Join("; ", kept.ToArray()));
                Assert.True(!Directory.Exists(e.Poc) && !File.Exists(e.Dll) && !File.Exists(e.Installed), "all gone");
            }
            finally
            {
                if (stageLock != null) stageLock.Dispose();
                if (dllLock != null) dllLock.Dispose();
                InstallTests.Cleanup(e.Root);
            }
        }

        // Only the dll is left (the game held it): the record lists it, the app shows the install with Uninstall
        // enabled, and the uninstall gate knows it writes the target.
        public static void Uninstall_LockedDllAloneKeepsTheRecord()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            FileStream dllLock = null;
            try
            {
                InstallTests.FirstInstall(e);
                dllLock = new FileStream(e.Dll, FileMode.Open, FileAccess.Read, FileShare.None);
                Maintenance.Uninstall(e.S, RecordOf(e), e.M);
                Assert.True(!Directory.Exists(e.Poc), "the install folder is gone");
                InstallRecord left = OwnedFiles.Load(e.Installed);
                Assert.True(left != null && left.Files.Count == 1 && Find(left, e.Dll) != null, "the record lists the dll alone");
                StartupPlan p = PlanFor(e);
                Assert.True(p.CanUninstall, "Uninstall stays enabled: " + p.Status);
                Assert.True(p.Status.Contains(Settings.DllName), "the status names the dll left behind: " + p.Status);
                Assert.True(!p.CanPlay && !p.CanRepair, "nothing to play or repair");
                int[] calls = { 0 };
                ActionGateResult g = ActionGate.Check("uninstall", e.S, null, new FakeProbe(false), delegate(string d) { calls[0]++; return true; });
                Assert.True(!g.Refused && g.WritesTarget, "uninstall writes the target");
                dllLock.Dispose(); dllLock = null;
                Maintenance.Uninstall(e.S, RecordOf(e), e.M);
                Assert.True(!File.Exists(e.Dll) && !File.Exists(e.Installed), "the second run removes the dll and the record");
            }
            finally
            {
                if (dllLock != null) dllLock.Dispose();
                InstallTests.Cleanup(e.Root);
            }
        }

        // ---- Repair and the menu check ----

        public static void MenusStale_ReadsTheVerdict()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            try
            {
                InstallTests.FirstInstall(e);
                MenuRunner run = new MenuRunner();
                InstallOptions o = e.Options(new FakeProbe(false));
                o.Runner = run;
                run.Verdict = "stale";
                Assert.True(Maintenance.MenusStale(e.S, e.M, o), "MENUS stale -> true");
                Assert.True(run.Extras.Contains("--check-menus"), "runs --check-menus");
                run.Verdict = "ok";
                Assert.True(!Maintenance.MenusStale(e.S, e.M, o), "MENUS ok -> false");
                run.Exit = 2;
                Assert.Throws<InstallException>(delegate { Maintenance.MenusStale(e.S, e.M, o); });
            }
            finally { InstallTests.Cleanup(e.Root); }
        }

        public static void Repair_SwapsOnlyMenus()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            try
            {
                InstallTests.FirstInstall(e);
                string stage = Path.Combine(e.Poc, @"pikes\usa__pikes_peak.nefs");
                string screens = Path.Combine(e.Poc, @"menu\screens.bin");
                string stageHash = Sha256File.Of(stage), dllHash = Sha256File.Of(e.Dll);
                string oldScreens = File.ReadAllText(screens);
                File.WriteAllText(Path.Combine(e.Poc, "pikes_plugin.ini"), "[pikes]\nall_classes=0\n"); // the user's setting
                MenuRunner run = new MenuRunner();
                InstallOptions o = e.Options(new FakeProbe(false));
                o.Runner = run;
                InstallResult res = Maintenance.Repair(e.S, e.M, o);
                Assert.True(res.Ok, "repair succeeds: " + res.Message);
                Assert.Equal("--steps menus", string.Join(" ", run.Extras.ToArray()), "only the menus step runs");
                Assert.True(run.SeenRoot.EndsWith(@"work\next"), "builds into work\\next");
                Assert.True(File.ReadAllText(screens) != oldScreens && File.ReadAllText(screens).EndsWith("menus v2"), "menu replaced");
                Assert.Equal(stageHash, Sha256File.Of(stage), "stage archive untouched");
                Assert.Equal(dllHash, Sha256File.Of(e.Dll), "plugin dll untouched");
                Assert.Equal("[pikes]\nall_classes=0\n", File.ReadAllText(Path.Combine(e.Poc, "pikes_plugin.ini")), "settings kept");
                Assert.True(!Directory.Exists(Path.Combine(e.Poc, @"work\next")) && !Directory.Exists(Path.Combine(e.Poc, @"work\old")),
                    "staging cleaned up");
                InstallRecord r = RecordOf(e);
                Assert.Equal("1.0.0", r.ModVersion, "version kept");
                OwnedFile rs = Find(r, screens);
                Assert.True(rs != null && rs.Sha256 == Sha256File.Of(screens), "record has the new menu hash");
                OwnedFile st = Find(r, stage);
                Assert.True(st != null && st.Sha256 == stageHash, "record keeps the stage archive");
                Assert.True(Find(r, e.Dll) != null, "record keeps the dll");
                // Uninstall after a repair still removes everything.
                List<string> kept = Maintenance.Uninstall(e.S, r, e.M);
                Assert.True(!File.Exists(stage) && !File.Exists(screens), "uninstall after repair removes the files");
                Assert.True(!Directory.Exists(e.Poc), "with the changed plugin settings and the folder: " + string.Join("; ", kept.ToArray()));
            }
            finally { InstallTests.Cleanup(e.Root); }
        }

        public static void Repair_FailureKeepsInstall()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            try
            {
                InstallTests.FirstInstall(e);
                string screens = Path.Combine(e.Poc, @"menu\screens.bin");
                string before = File.ReadAllText(screens);
                MenuRunner run = new MenuRunner();
                run.Exit = 2;
                InstallOptions o = e.Options(new FakeProbe(false));
                o.Runner = run;
                InstallResult res = Maintenance.Repair(e.S, e.M, o);
                Assert.True(!res.Ok, "failed repair is not ok");
                Assert.Equal(2, res.ExitCode, "exit code kept");
                Assert.Equal(before, File.ReadAllText(screens), "menu unchanged");
                Assert.True(!Directory.Exists(Path.Combine(e.Poc, @"work\next")), "staging removed");
            }
            finally { InstallTests.Cleanup(e.Root); }
        }

        // ---- self-update ----

        public static void SelfUpdate_RenameAndCleanup()
        {
            string dir = InstallTests.TempDir();
            try
            {
                string exe = Path.Combine(dir, "PikesPeakInstaller.exe");
                string fresh = Path.Combine(dir, "download.tmp");
                File.WriteAllText(exe, "old version");
                File.WriteAllText(fresh, "new version");
                List<string> started = new List<string>();
                int exits = 0;
                SelfUpdater.Apply(exe, fresh, delegate(string x) { started.Add(x); }, delegate() { exits++; });
                Assert.Equal("new version", File.ReadAllText(exe), "new exe in place");
                string old = Path.Combine(dir, "PikesPeakInstaller.old.exe");
                Assert.Equal("old version", File.ReadAllText(old), "old exe renamed");
                Assert.True(!File.Exists(fresh), "download moved");
                Assert.Equal(1, started.Count, "new exe started once");
                Assert.Equal(exe, started[0], "the exe path is started");
                Assert.Equal(1, exits, "current process asked to exit");
                SelfUpdater.CleanupOld(exe);
                Assert.True(!File.Exists(old), "old exe removed at the next start");
                Assert.True(File.Exists(exe), "current exe kept");
                SelfUpdater.CleanupOld(exe); // nothing to do: no error
            }
            finally { InstallTests.Cleanup(dir); }
        }

        public static void SelfUpdate_MissingDownloadChangesNothing()
        {
            string dir = InstallTests.TempDir();
            try
            {
                string exe = Path.Combine(dir, "PikesPeakInstaller.exe");
                File.WriteAllText(exe, "old version");
                bool started = false;
                Assert.Throws<FileNotFoundException>(delegate
                {
                    SelfUpdater.Apply(exe, Path.Combine(dir, "missing.tmp"), delegate(string x) { started = true; }, delegate() { });
                });
                Assert.Equal("old version", File.ReadAllText(exe), "exe untouched when the download is missing");
                Assert.True(!started, "nothing started");
            }
            finally { InstallTests.Cleanup(dir); }
        }

        public static void SelfUpdate_FailedMoveRestoresExe()
        {
            string dir = InstallTests.TempDir();
            try
            {
                string exe = Path.Combine(dir, "PikesPeakInstaller.exe");
                string fresh = Path.Combine(dir, "download.tmp");
                File.WriteAllText(exe, "old version");
                File.WriteAllText(fresh, "new version");
                bool started = false, exited = false;
                // An open handle without delete sharing makes the move of the new file fail after the old one was renamed.
                using (FileStream held = new FileStream(fresh, FileMode.Open, FileAccess.Read, FileShare.Read))
                {
                    Assert.Throws<IOException>(delegate
                    {
                        SelfUpdater.Apply(exe, fresh, delegate(string x) { started = true; }, delegate() { exited = true; });
                    });
                }
                Assert.True(File.Exists(exe), "the running exe is back in place");
                Assert.Equal("old version", File.ReadAllText(exe), "with its old content");
                Assert.True(!File.Exists(SelfUpdater.OldPath(exe)), "no .old.exe left behind");
                Assert.True(File.Exists(fresh), "the download stays for another try");
                Assert.True(!started && !exited, "nothing started, no exit");
            }
            finally { InstallTests.Cleanup(dir); }
        }

        // ---- confinement of the state folder and the install folder ----

        public static void Uninstall_StateFolderStaysConfined()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            try
            {
                InstallTests.FirstInstall(e);
                string state = e.S.StateDir;
                Directory.CreateDirectory(Path.Combine(state, "python"));
                File.WriteAllText(Path.Combine(state, @"python\python.exe"), "runtime");
                Directory.CreateDirectory(Path.Combine(state, "downloads"));
                File.WriteAllText(Path.Combine(state, @"downloads\pikes-peak-1.0.0.zip"), "package");
                File.WriteAllText(Path.Combine(state, @"downloads\holiday.jpg"), "a foreign file");
                File.WriteAllText(Path.Combine(state, "build.log"), "log");
                File.WriteAllText(Path.Combine(state, "app.log"), "log");
                string beside = Path.Combine(e.Root, "beside-state.txt");
                File.WriteAllText(beside, "next to the state folder");
                Maintenance.Uninstall(e.S, RecordOf(e), e.M);
                Assert.True(!File.Exists(Path.Combine(state, @"python\python.exe")), "runtime removed");
                Assert.True(!File.Exists(Path.Combine(state, @"downloads\pikes-peak-1.0.0.zip")), "our package download removed");
                Assert.True(File.Exists(Path.Combine(state, @"downloads\holiday.jpg")), "a foreign file in downloads survives");
                Assert.True(File.Exists(Path.Combine(state, "build.log")), "build.log survives");
                Assert.True(File.Exists(Path.Combine(state, "app.log")), "app.log survives");
                Assert.True(File.Exists(beside), "a file next to the state folder survives");
                Assert.True(!File.Exists(e.Installed), "installed.json removed");
            }
            finally { InstallTests.Cleanup(e.Root); }
        }

        public static void Uninstall_JunctionedInstallFolderIsNotDeletedThrough()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            try
            {
                InstallTests.FirstInstall(e);
                InstallRecord r = RecordOf(e);
                // The install folder moves elsewhere and a junction takes its place.
                string real = Path.Combine(e.Root, "real_poc");
                Directory.Move(e.Poc, real);
                if (!MakeJunction(e.Poc, real))
                    throw new AssertException("mklink /J could not create a junction; the link tests cannot run on this machine");
                string stage = Path.Combine(real, @"pikes\usa__pikes_peak.nefs");
                List<string> kept = Maintenance.Uninstall(e.S, r, e.M);
                try
                {
                    Assert.True(File.Exists(stage), "nothing was deleted through the junctioned install folder");
                    Assert.True(Directory.Exists(real), "the junction target stays");
                    Assert.True(Directory.Exists(e.Poc), "the junction itself is kept");
                    Assert.True(KeptHas(kept, Path.Combine(e.Poc, "pikes")), "the entries are reported");
                }
                finally { try { Directory.Delete(e.Poc); } catch (Exception) { } }
            }
            finally { InstallTests.Cleanup(e.Root); }
        }

        // ---- a partial swap that fails half way ----

        public static void Swap_PartialFailureRollsBack()
        {
            InstallTests.Env e = InstallTests.MakeEnv();
            FileStream held = null;
            try
            {
                InstallTests.FirstInstall(e);
                string screens = Path.Combine(e.Poc, @"menu\screens.bin");
                string oldMenu = File.ReadAllText(screens);
                byte[] recordBefore = File.ReadAllBytes(e.Installed);
                string dllHash = Sha256File.Of(e.Dll);
                string next = Path.Combine(e.Poc, @"work\next");
                string newMenu = Path.Combine(next, @"install\menu");
                Directory.CreateDirectory(newMenu);
                File.WriteAllText(Path.Combine(next, ".pikes-installer"), "");
                File.WriteAllText(Path.Combine(newMenu, "screens.bin"), "screens new");
                File.WriteAllText(Path.Combine(next, "BUILD_OK"), "");
                // The old menu is moved aside first; moving the new folder in then fails because a file inside is open.
                held = new FileStream(Path.Combine(newMenu, "screens.bin"), FileMode.Open, FileAccess.Read, FileShare.None);
                InstallResult res = StagedInstall.Swap(e.S, e.M, e.Options(new FakeProbe(false)), new string[] { "menu" });
                Assert.True(!res.Ok, "the swap fails: " + res.Message);
                held.Dispose();
                held = null;
                Assert.Equal(oldMenu, File.ReadAllText(screens), "the old menu is back");
                byte[] after = File.ReadAllBytes(e.Installed);
                Assert.Equal(Convert.ToBase64String(recordBefore), Convert.ToBase64String(after), "installed.json is byte-identical");
                Assert.Equal(dllHash, Sha256File.Of(e.Dll), "the plugin dll is in place");
                Assert.True(!File.Exists(e.S.Journal), "the journal is cleared");
            }
            finally
            {
                if (held != null) held.Dispose();
                InstallTests.Cleanup(e.Root);
            }
        }

        // ---- support zip ----

        public static void SupportZip_ContentsOnly()
        {
            string root = InstallTests.TempDir();
            try
            {
                string desktop = Path.Combine(root, "Desktop"), state = Path.Combine(root, "state"), poc = Path.Combine(root, "poc");
                Directory.CreateDirectory(state);
                Directory.CreateDirectory(poc);
                Directory.CreateDirectory(Path.Combine(poc, "pikes"));
                foreach (string n in new string[] { "app.log", "build.log", "installed.json", "last-build-result.json" })
                    File.WriteAllText(Path.Combine(state, n), n + " text");
                foreach (string n in new string[] { "build-result.json", "plugin.log", "pikes_plugin.ini", "pikes_frontend.nefs" })
                    File.WriteAllText(Path.Combine(poc, n), n + " text");
                File.WriteAllText(Path.Combine(poc, @"pikes\usa__pikes_peak.nefs"), "archive");
                File.WriteAllText(Path.Combine(state, "secret.txt"), "not for the zip");
                string zip = SupportZip.Create(desktop, state, poc);
                Assert.True(File.Exists(zip), "zip written");
                Assert.True(Path.GetDirectoryName(zip) == desktop, "zip is on the desktop folder");
                string name = Path.GetFileName(zip);
                Assert.True(System.Text.RegularExpressions.Regex.IsMatch(name, @"^PikesPeak-support-\d{8}-\d{4}\.zip$"), "name: " + name);
                List<string> names = Entries(zip);
                Assert.Equal("app.log,build-result.json,build.log,installed.json,last-build-result.json,plugin.log", string.Join(",", names.ToArray()), "exactly the six files");
                using (ZipArchive z = ZipFile.OpenRead(zip))
                using (StreamReader rd = new StreamReader(z.GetEntry("plugin.log").Open()))
                    Assert.Equal("plugin.log text", rd.ReadToEnd(), "content copied");

                // Only what exists.
                File.Delete(Path.Combine(poc, "plugin.log"));
                File.Delete(Path.Combine(state, "app.log"));
                File.Delete(zip);
                zip = SupportZip.Create(desktop, state, poc);
                Assert.Equal("build-result.json,build.log,installed.json,last-build-result.json", string.Join(",", Entries(zip).ToArray()), "missing files are skipped");
            }
            finally { InstallTests.Cleanup(root); }
        }

        public static void SupportZip_ReadsLockedLog()
        {
            string root = InstallTests.TempDir();
            try
            {
                string desktop = Path.Combine(root, "d"), state = Path.Combine(root, "s"), poc = Path.Combine(root, "p");
                Directory.CreateDirectory(state);
                Directory.CreateDirectory(poc);
                string log = Path.Combine(poc, "plugin.log");
                using (FileStream held = new FileStream(log, FileMode.Create, FileAccess.Write, FileShare.Read))
                {
                    byte[] b = Encoding.ASCII.GetBytes("game is writing");
                    held.Write(b, 0, b.Length);
                    held.Flush();
                    string zip = SupportZip.Create(desktop, state, poc);
                    Assert.Equal("plugin.log", string.Join(",", Entries(zip).ToArray()), "a log the game holds open is still included");
                }
            }
            finally { InstallTests.Cleanup(root); }
        }

        static List<string> Entries(string zip)
        {
            List<string> names = new List<string>();
            using (ZipArchive z = ZipFile.OpenRead(zip))
                foreach (ZipArchiveEntry en in z.Entries) names.Add(en.FullName);
            names.Sort(StringComparer.Ordinal);
            return names;
        }
    }
}
