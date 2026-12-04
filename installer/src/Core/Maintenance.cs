using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;

namespace PikesPeak
{
    // Play, Update check, Repair and Uninstall of an installed Pikes Peak.
    public static class Maintenance
    {
        public const string PlayUri = "steam://rungameid/690790";
        public const string MenusCheckLog = "menus-check.log";

        // ---- Play ----

        // Starts DiRT Rally 2.0 through Steam (the URI is fixed).
        public static void Play()
        {
            Play(null);
        }

        // launcher receives the URI; the default starts it through the shell (Process.Start).
        public static void Play(Action<string> launcher)
        {
            if (launcher == null)
                launcher = delegate(string uri)
                {
                    ProcessStartInfo psi = new ProcessStartInfo(uri);
                    psi.UseShellExecute = true;
                    Process.Start(psi);
                };
            launcher(PlayUri);
        }

        // ---- Update ----

        // True when the manifest's mod version is newer than the installed one (System.Version compare). An
        // unparsable version on either side offers nothing; the reason goes to log.
        public static bool UpdateAvailable(InstallRecord r, Manifest m)
        {
            return UpdateAvailable(r, m, null);
        }

        public static bool UpdateAvailable(InstallRecord r, Manifest m, Action<string> log)
        {
            if (r == null || m == null || m.Mod == null) return false;
            Version have, want;
            if (!Version.TryParse(r.ModVersion ?? "", out have))
            {
                if (log != null) log("installed version \"" + r.ModVersion + "\" is not a version number; no update offered");
                return false;
            }
            if (!Version.TryParse(m.Mod.Version ?? "", out want))
            {
                if (log != null) log("manifest version \"" + m.Mod.Version + "\" is not a version number; no update offered");
                return false;
            }
            return want > have;
        }

        // ---- menus ----

        static string PythonFor(Settings s)
        {
            if (!string.IsNullOrEmpty(s.DevPython)) return Path.GetFullPath(s.DevPython);
            string exe = Path.Combine(s.State, @"python\python.exe");
            if (!File.Exists(exe)) throw new InstallException("The Python runtime is missing; run Update or Repair from a fresh install.");
            return exe;
        }

        static InstallOptions Opts(InstallOptions options)
        {
            InstallOptions o = options ?? new InstallOptions();
            if (o.Probe == null) o.Probe = new GameProcessProbe();
            if (o.Runner == null) o.Runner = new BuildRunner();
            if (o.Report == null) o.Report = delegate(string x) { };
            if (o.Sleep == null) o.Sleep = delegate(int ms) { System.Threading.Thread.Sleep(ms); };
            return o;
        }

        // Runs build_all.py --check-menus on the installed folder: true for "MENUS stale" (the game's menu files
        // changed since the menus were built). Throws InstallException when the check itself fails.
        public static bool MenusStale(Settings s, Manifest m, InstallOptions options)
        {
            InstallOptions o = Opts(options);
            string verdict = null, failMessage = null;
            // Its own log file: build.log (a failed install's evidence for the support zip) is not overwritten.
            IBuildRunner runner = o.Runner;
            if (runner is BuildRunner) { BuildRunner own = new BuildRunner(); own.LogFileName = MenusCheckLog; runner = own; }
            int code = runner.Run(PythonFor(s), s.Poc, s, s.Poc, new string[] { "--check-menus" }, delegate(BuildEvent ev)
            {
                if (ev.Kind == BuildRunner.Menus) verdict = ev.Text;
                if (ev.Kind == BuildRunner.Fail) failMessage = ev.Text;
            });
            if (verdict == "stale") return true;
            if (verdict == "ok") return false;
            int shown = code != 0 ? code : 1;
            throw new InstallException(BuildRunner.Describe(shown, failMessage, s, m));
        }

        // Rebuilds only the menus (build_all.py --steps menus into work\next) and swaps only menu\.
        public static InstallResult Repair(Settings s, Manifest m, InstallOptions options)
        {
            InstallOptions o = Opts(options);
            InstallResult fail = new InstallResult();
            fail.ExitCode = 1;
            try
            {
                InstallRecord r = StagedInstall.LoadRecord(s, o.Report);
                if (!StagedInstall.RecordsFolder(r, s.Poc))
                {
                    fail.Message = "There is no install of this app in " + s.Poc + ", so there is nothing to repair.";
                    return fail;
                }
                string python = PythonFor(s);
                if (File.Exists(s.Journal))
                {
                    List<string> errors = StagedInstall.Rollback(s);
                    if (errors.Count > 0)
                    {
                        fail.Message = "An earlier install was interrupted and could not be undone: " + string.Join("; ", errors.ToArray());
                        return fail;
                    }
                }
                string next = s.Next;
                if (Directory.Exists(next)) StagedInstall.DeleteTree(next);
                Directory.CreateDirectory(next);
                File.WriteAllText(Path.Combine(next, StagedInstall.MarkerName), "made by PikesPeakInstaller\n");

                o.Report("Rebuilding the menus");
                string failMessage = null;
                bool sawOk = false;
                int code = o.Runner.Run(python, s.Poc, s, next, new string[] { "--steps", "menus" }, delegate(BuildEvent ev)
                {
                    if (ev.Kind == BuildRunner.Fail) failMessage = ev.Text;
                    if (ev.Kind == BuildRunner.Ok) sawOk = true;
                    if (o.OnEvent != null) o.OnEvent(ev);
                });
                if (code != 0 || !sawOk)
                {
                    int shown = code != 0 ? code : 1;
                    Discard(next, o);
                    fail.ExitCode = shown;
                    fail.Message = BuildRunner.Describe(shown, failMessage ?? (code == 0 ? "the build ended without a result line" : null), s, m);
                    return fail;
                }
                string menu = Path.Combine(next, "menu");
                foreach (string f in new string[] { "screens.bin", "states.bin", "flow.bin", "replace.txt" })
                {
                    if (!File.Exists(Path.Combine(menu, f)))
                    {
                        Discard(next, o);
                        fail.Message = "The menu rebuild reported success but made no menu\\" + f + ".";
                        return fail;
                    }
                }
                string inst = Path.Combine(next, "install");
                Directory.CreateDirectory(inst);
                Directory.Move(menu, Path.Combine(inst, "menu"));
                File.WriteAllText(Path.Combine(next, StagedInstall.BuildOkName), "");
            }
            catch (InstallException e)
            {
                fail.Message = e.Message;
                return fail;
            }
            catch (Exception e)
            {
                Discard(s.Next, o);
                fail.Message = "Repair failed: " + e.Message + " Please make a support zip and send it to the mod's author.";
                return fail;
            }
            InstallResult res = StagedInstall.Swap(s, m, o, new string[] { "menu" });
            if (res.Ok) res.Message = "The menus were rebuilt for your game.";
            return res;
        }

        static void Discard(string next, InstallOptions o)
        {
            try { if (Directory.Exists(next)) StagedInstall.DeleteTree(next); }
            catch (Exception e) { o.Report("could not remove " + next + ": " + e.Message); }
        }

        // ---- Uninstall ----

        static bool IsLink(string path)
        {
            try { return (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0; }
            catch (Exception) { return false; }
        }

        // The first folder between poc (exclusive) and path (exclusive) that is a link, or null.
        static string LinkAbove(string poc, string path)
        {
            string dir = Path.GetDirectoryName(path);
            string root = poc.TrimEnd((char)92);
            while (!string.IsNullOrEmpty(dir) && dir.Length > root.Length)
            {
                if (IsLink(dir)) return dir;
                dir = Path.GetDirectoryName(dir);
            }
            return null;
        }

        static void ForceDelete(string file)
        {
            FileAttributes a = File.GetAttributes(file);
            if ((a & FileAttributes.ReadOnly) != 0) File.SetAttributes(file, a & ~FileAttributes.ReadOnly);
            File.Delete(file);
        }

        // Removes what this app installed and nothing else; returns what it kept, each with the reason.
        // - Recorded files are deleted only inside <Target>\_pikes_peak_poc\ (plus the one dll path), only while their
        //   hash still matches the record; the dll only when its hash is one the manifest lists.
        // - Nothing outside that folder is touched; links (junctions, symlinks) are never followed.
        // - Only when the record covers the folder ("ours"): the plugin's own files there (plugin.log, and
        //   pikes_plugin.ini whatever the plugin wrote into it), this app's staging (work\next with our marker, and
        //   work\old unless an interrupted install's journal still needs it), then empty folders.
        // - The Python runtime and downloads under the state folder.
        // - installed.json is rewritten with the recorded files that are still there (in use, changed), so the app
        //   still knows the folder and Uninstall can run again; it is deleted when none is left.
        public static List<string> Uninstall(Settings s, InstallRecord r, Manifest m)
        {
            List<string> kept = new List<string>();
            List<OwnedFile> remain = new List<OwnedFile>();
            string poc = s.Poc, dll = s.DllPath;
            bool ours = r != null && StagedInstall.RecordsFolder(r, poc);
            bool pocIsLink = Directory.Exists(poc) && IsLink(poc); // a junctioned install folder is never deleted through
            if (r != null)
            {
                foreach (OwnedFile f in r.Files)
                {
                    string full;
                    try { full = Path.GetFullPath(f.Path); }
                    catch (Exception) { kept.Add(f.Path + ": not a usable path"); continue; }
                    bool foreign = false;
                    try { foreign = RemoveRecorded(f, full, poc, dll, pocIsLink, ours, m, kept); }
                    catch (Exception e) { kept.Add(full + ": could not be removed (" + e.Message + ")"); }
                    if (!foreign && (File.Exists(full) || Directory.Exists(full))) remain.Add(f);
                }
            }
            if (ours && Directory.Exists(poc) && !pocIsLink)
            {
                foreach (string name in StagedInstall.PluginRuntimeFiles)
                {
                    string p = Path.Combine(poc, name);
                    try { if (File.Exists(p)) ForceDelete(p); }
                    catch (Exception e) { kept.Add(p + ": could not be removed (" + e.Message + ")"); }
                }
                RemoveStaging(s, kept);
                RemoveEmptyFolders(poc);
                ListLeftovers(poc, kept);
                try { if (Directory.Exists(poc) && Directory.GetFileSystemEntries(poc).Length == 0) Directory.Delete(poc); }
                catch (Exception) { }
            }
            string state = s.State;
            foreach (string name in new string[] { "python", "python_downloads" })
            {
                string d = Path.Combine(state, name);
                try { if (Directory.Exists(d) && !IsLink(d)) StagedInstall.DeleteTree(d); }
                catch (Exception e) { kept.Add(d + ": could not be removed (" + e.Message + ")"); }
            }
            // "downloads" may hold other things: only this app's package downloads go.
            string dl = Path.Combine(state, "downloads");
            try
            {
                if (Directory.Exists(dl) && !IsLink(dl))
                {
                    foreach (string z in Directory.GetFiles(dl, "pikes-peak-*.zip")) ForceDelete(z);
                    if (Directory.GetFileSystemEntries(dl).Length == 0) Directory.Delete(dl);
                }
            }
            catch (Exception e) { kept.Add(dl + ": could not be cleaned (" + e.Message + ")"); }
            try
            {
                if (remain.Count > 0)
                {
                    InstallRecord left = new InstallRecord();
                    left.ModVersion = r.ModVersion;
                    left.Files = remain;
                    OwnedFiles.Save(s.InstalledJson, left);
                }
                else if (File.Exists(s.InstalledJson)) ForceDelete(s.InstalledJson);
            }
            catch (Exception e) { kept.Add(s.InstalledJson + ": could not be updated (" + e.Message + ")"); }
            return kept;
        }

        // One recorded entry; true when it turned out not to be this mod's (another mod's dll): it leaves the record.
        static bool RemoveRecorded(OwnedFile f, string full, string poc, string dll, bool pocIsLink, bool ours, Manifest m, List<string> kept)
        {
            if (string.Equals(full, dll, StringComparison.OrdinalIgnoreCase))
            {
                if (!File.Exists(full)) return false;
                string have = Sha256File.Of(full);
                // ours: the hash this app recorded for it, or (when a manifest is at hand) one the manifest lists
                if (string.Equals(have, f.Sha256, StringComparison.OrdinalIgnoreCase) || (m != null && Precheck.HashIn(have, m.PluginSha256)))
                {
                    ForceDelete(full);
                    return false;
                }
                kept.Add(full + ": not this mod's plugin (another mod's file, or changed)");
                return true;
            }
            if (!StagedInstall.IsInside(poc, full))
            {
                kept.Add(f.Path + ": outside " + poc + ", not touched");
                return false;
            }
            if (pocIsLink)
            {
                kept.Add(full + ": the install folder is a link (" + poc + "), not followed");
                return false;
            }
            string link = LinkAbove(poc, full);
            if (link != null)
            {
                kept.Add(full + ": inside a link (" + link + "), not followed");
                return false;
            }
            if (Directory.Exists(full))
            {
                if (IsLink(full)) Directory.Delete(full, false); // the link itself, never what it points to
                else kept.Add(full + ": a folder where a file was recorded");
                return false;
            }
            if (!File.Exists(full)) return false;
            // The plugin rewrites its settings during play: in our folder they go whatever their content.
            bool runtime = ours && StagedInstall.IsPluginRuntimeFile(Path.GetFileName(full))
                && string.Equals(Path.GetDirectoryName(full).TrimEnd((char)92), poc.TrimEnd((char)92), StringComparison.OrdinalIgnoreCase);
            if (runtime || string.Equals(Sha256File.Of(full), f.Sha256, StringComparison.OrdinalIgnoreCase)) ForceDelete(full);
            else kept.Add(full + ": changed since it was installed");
            return false;
        }

        // This app's staging in work\: work\next only with our marker; work\old (a completed install's leftover) only
        // when no journal needs it; links are removed as links, never entered.
        static void RemoveStaging(Settings s, List<string> kept)
        {
            if (!Directory.Exists(s.Work) || IsLink(s.Work)) return;
            try
            {
                if (Directory.Exists(s.Next) && File.Exists(Path.Combine(s.Next, StagedInstall.MarkerName))) StagedInstall.DeleteTree(s.Next);
            }
            catch (Exception e) { kept.Add(s.Next + ": could not be removed (" + e.Message + ")"); }
            try
            {
                if (Directory.Exists(s.Old) && !File.Exists(s.Journal)) StagedInstall.DeleteTree(s.Old);
            }
            catch (Exception e) { kept.Add(s.Old + ": could not be removed (" + e.Message + ")"); }
        }

        // What the window shows after Uninstall: plain when nothing of the install is left; otherwise it says that the
        // record keeps what is still there and that Uninstall can run again. Then the kept entries.
        public static string UninstallMessage(Settings s, List<string> kept)
        {
            bool left = s.HasTarget && StagedInstall.RecordsTarget(StagedInstall.LoadRecord(s, null), s.Poc);
            StringBuilder sb = new StringBuilder(left
                ? "Pikes Peak was not completely uninstalled: some of its files are still there (in use by another program, "
                    + "or changed since the install; they are listed below). The app keeps a record of them: close the program "
                    + "that uses them and click Uninstall again, or delete changed files by hand."
                : "Pikes Peak was uninstalled.");
            if (kept != null && kept.Count > 0)
            {
                sb.Append("\r\n\r\nKept:");
                foreach (string k in kept) sb.Append("\r\n").Append(k);
            }
            return sb.ToString();
        }

        // Deletes empty folders below dir (never entering links); dir itself stays.
        static void RemoveEmptyFolders(string dir)
        {
            string[] subs;
            try { subs = Directory.GetDirectories(dir); }
            catch (Exception) { return; }
            foreach (string sub in subs)
            {
                if (IsLink(sub)) continue;
                RemoveEmptyFolders(sub);
                try { if (Directory.GetFileSystemEntries(sub).Length == 0) Directory.Delete(sub); }
                catch (Exception) { }
            }
        }

        // Everything still in dir was not installed by this app (or was changed): says so, file by file; links are
        // reported and never entered.
        static void ListLeftovers(string dir, List<string> kept)
        {
            string[] files, subs;
            try { files = Directory.GetFiles(dir); subs = Directory.GetDirectories(dir); }
            catch (Exception) { return; }
            foreach (string f in files)
            {
                string prefix = f + ":";
                if (!kept.Exists(delegate(string k) { return k.StartsWith(prefix, StringComparison.OrdinalIgnoreCase); }))
                    kept.Add(f + ": not installed by this app, kept");
            }
            foreach (string sub in subs)
            {
                if (IsLink(sub)) kept.Add(sub + ": a link, not followed or removed");
                else ListLeftovers(sub, kept);
            }
        }
    }
}
