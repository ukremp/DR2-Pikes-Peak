using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Net.Http;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;

namespace PikesPeak
{
    // A failure whose Message is meant for the user as it is.
    public class InstallException : Exception
    {
        public InstallException(string m) : base(m) { }
    }

    public class InstallOptions
    {
        public IProcessProbe Probe;             // default GameProcessProbe
        public IBuildRunner Runner;             // default BuildRunner
        public Downloader Downloader;           // default over HttpClientHandler (package and Python downloads only)
        public Action<string> Report;           // status lines for the window or console
        public Action<BuildEvent> OnEvent;      // build_all's protocol events
        public Func<string, bool> ConfirmMismatch; // output hash differs: true = install anyway (unverified); default cancel
        public int PollMs = 2000;               // Swap's wait while the game runs
        public Action<int> Sleep;               // default Thread.Sleep
    }

    public class InstallResult
    {
        public bool Ok, Cancelled;
        public int ExitCode;
        public string Message;
        public List<Problem> Problems = new List<Problem>();
    }

    // Install = extract the package and build into work\next, check, then Swap the new files in. The installed files
    // change only inside Swap, which journals every move so a failure (or a crash, at the next OnStart) puts the old
    // install back.
    public static class StagedInstall
    {
        public const string MarkerName = ".pikes-installer";   // work\next was made by this app
        public const string BuildOkName = "BUILD_OK";          // work\next holds a finished, checked build
        public const string JournalName = "pikes-swap.journal";
        public const string WaitMessage = "Close DiRT Rally 2.0 to finish";
        public const string LastBuildResultName = "last-build-result.json";   // in the state folder, for the support zip
        const string IniName = "pikes_plugin.ini";
        // The plugin's own files in the install folder: its log, and its settings, which it rewrites during play
        // (remembered time of day and conditions). Ours whatever their content.
        public static readonly string[] PluginRuntimeFiles = { "plugin.log", IniName };

        public static bool IsPluginRuntimeFile(string name)
        {
            foreach (string n in PluginRuntimeFiles) if (string.Equals(n, name, StringComparison.OrdinalIgnoreCase)) return true;
            return false;
        }
        static readonly string[] MenuFiles = { "screens.bin", "states.bin", "flow.bin", "replace.txt" };
        // Top-level names of the install folder that Swap never moves (the app's work area and the plugin's own files).
        static readonly string[] Reserved = { "work", "logs", "plugin.log", "installed.json" };

        static InstallOptions Defaults(InstallOptions o)
        {
            InstallOptions r = o ?? new InstallOptions();
            if (r.Probe == null) r.Probe = new GameProcessProbe();
            if (r.Runner == null) r.Runner = new BuildRunner();
            if (r.Report == null) r.Report = delegate(string m) { };
            if (r.Sleep == null) r.Sleep = delegate(int ms) { Thread.Sleep(ms); };
            if (r.ConfirmMismatch == null) r.ConfirmMismatch = delegate(string m) { return false; };
            return r;
        }

        static InstallResult Failed(string message, int code)
        {
            InstallResult r = new InstallResult();
            r.Message = message;
            r.ExitCode = code;
            return r;
        }

        // ---- ownership and path confinement ----

        // True when path (after resolving .. and the like) lies strictly inside root.
        public static bool IsInside(string root, string path)
        {
            try
            {
                string r = Path.GetFullPath(root).TrimEnd((char)92, '/') + (char)92;
                string p = Path.GetFullPath(path);
                return p.StartsWith(r, StringComparison.OrdinalIgnoreCase) && p.Length > r.Length;
            }
            catch (Exception)
            {
                return false;
            }
        }

        // The record in installed.json, or null (no record, or a malformed one: the reason goes to log).
        public static InstallRecord LoadRecord(Settings s, Action<string> log)
        {
            string reason;
            InstallRecord r = OwnedFiles.TryLoad(s.InstalledJson, out reason);
            if (reason != null && log != null) log("ignoring installed.json: " + reason);
            return r;
        }

        // True when the record lists at least one file inside poc (records hold full paths, so a record for another
        // target folder does not count).
        public static bool RecordsFolder(InstallRecord r, string poc)
        {
            if (r == null) return false;
            foreach (OwnedFile f in r.Files) if (IsInside(poc, f.Path)) return true;
            return false;
        }

        // True when the record lists a file inside poc or the plugin dll next to it (what Uninstall may still have to
        // remove: an uninstall that could not delete the dll leaves a record of the dll alone).
        public static bool RecordsTarget(InstallRecord r, string poc)
        {
            if (RecordsFolder(r, poc)) return true;
            if (r == null || string.IsNullOrEmpty(poc)) return false;
            string dll;
            try { dll = Path.Combine(Path.GetDirectoryName(Path.GetFullPath(poc)), Settings.DllName); }
            catch (Exception) { return false; }
            foreach (OwnedFile f in r.Files) if (SamePath(f.Path, dll)) return true;
            return false;
        }

        // The install folder is ours when installed.json records it, or when it holds nothing but this app's
        // staging area (work\next with our marker, work\old, the swap journal) from an unfinished first install and
        // the plugin's own files (plugin.log, pikes_plugin.ini) that an uninstall could not remove.
        public static bool FolderIsOurs(Settings s, out string reason)
        {
            reason = null;
            string poc = s.Poc;
            if (!Directory.Exists(poc)) return true;
            string why = null;
            InstallRecord r = LoadRecord(s, delegate(string m) { why = m; });
            if (RecordsFolder(r, poc)) return true;
            if (OnlyOurStaging(s)) return true;
            reason = why ?? (r == null ? "there is no record of an install" : "the install record does not list it");
            return false;
        }

        static bool OnlyOurStaging(Settings s)
        {
            foreach (string e in Directory.GetFileSystemEntries(s.Poc))
            {
                string n = Path.GetFileName(e);
                if (string.Equals(n, "work", StringComparison.OrdinalIgnoreCase) && Directory.Exists(e)) continue;
                if (IsPluginRuntimeFile(n) && File.Exists(e)) continue;
                return false;
            }
            if (!Directory.Exists(s.Work)) return true;
            foreach (string e in Directory.GetFileSystemEntries(s.Work))
            {
                string n = Path.GetFileName(e);
                if (string.Equals(n, "next", StringComparison.OrdinalIgnoreCase) && File.Exists(Path.Combine(e, MarkerName))) continue;
                if (string.Equals(n, "old", StringComparison.OrdinalIgnoreCase)) continue;
                if (string.Equals(n, JournalName, StringComparison.OrdinalIgnoreCase)) continue;
                return false;
            }
            return true;
        }

        // ---- start-up ----

        // Finishes what an earlier run left: rolls back an interrupted Swap, removes a work\next without BUILD_OK and
        // a leftover work\old. Touches nothing in a folder that is not ours. Returns notes for the log.
        public static List<string> OnStart(Settings s)
        {
            List<string> notes = new List<string>();
            if (!s.HasTarget || !Directory.Exists(s.Poc)) return notes;
            if (File.Exists(s.Journal))
            {
                List<string> errors = Rollback(s);
                notes.Add(errors.Count == 0 ? "an interrupted install was undone"
                    : "an interrupted install could not be fully undone: " + string.Join("; ", errors.ToArray()));
            }
            InstallRecord r = LoadRecord(s, delegate(string m) { notes.Add(m); });
            bool recorded = RecordsFolder(r, s.Poc);
            bool removedNext = false;
            if (Directory.Exists(s.Next) && !File.Exists(Path.Combine(s.Next, BuildOkName))
                && (recorded || File.Exists(Path.Combine(s.Next, MarkerName))))
            {
                try { DeleteTree(s.Next); removedNext = true; notes.Add("removed an unfinished build in " + s.Next); }
                catch (Exception e) { notes.Add("could not remove " + s.Next + ": " + e.Message); }
            }
            if (Directory.Exists(s.Old) && !File.Exists(s.Journal) && (recorded || removedNext))
            {
                try { DeleteTree(s.Old); notes.Add("removed " + s.Old); }
                catch (Exception e) { notes.Add("could not remove " + s.Old + ": " + e.Message); }
            }
            if (!recorded && removedNext)
            {
                RemoveIfEmpty(s.Work);
                RemoveIfEmpty(s.Poc);
            }
            return notes;
        }

        // ---- install ----

        public static InstallResult Install(Settings s, Manifest m, InstallOptions options)
        {
            InstallOptions o = Defaults(options);
            List<Problem> problems = Precheck.Run(s, m, o.Probe);
            if (problems.Count > 0)
            {
                List<string> msgs = new List<string>();
                foreach (Problem p in problems) msgs.Add(p.Message);
                InstallResult refused = Failed(string.Join("\n", msgs.ToArray()), 0);
                refused.Problems = problems;
                return refused;
            }
            bool pocExisted = Directory.Exists(s.Poc);
            string next = s.Next;
            string pkg = Path.Combine(next, "pkg");
            string inst = Path.Combine(next, "install");
            try
            {
                if (File.Exists(s.Journal))
                {
                    List<string> errors = Rollback(s);
                    if (errors.Count > 0)
                        throw new InstallException("An earlier install was interrupted and could not be undone: "
                            + string.Join("; ", errors.ToArray()));
                }
                if (Directory.Exists(next)) DeleteTree(next);
                Directory.CreateDirectory(next);
                File.WriteAllText(Path.Combine(next, MarkerName), "made by PikesPeakInstaller\n");

                o.Report("Checking the package");
                string zip = GetPackage(s, m, o);
                SafeZip.ExtractInside(zip, pkg);

                string python = GetPython(s, m, o);

                string resultJson = Path.Combine(next, "build-result.json");
                if (File.Exists(resultJson)) File.Delete(resultJson);
                string lastResult = Path.Combine(s.State, LastBuildResultName);
                try { if (File.Exists(lastResult)) File.Delete(lastResult); }   // never an earlier build's as this one's
                catch (Exception e) { o.Report("could not remove " + lastResult + ": " + e.Message); }
                o.Report("Building Pikes Peak (up to about " + m.Mod.Minutes + " minutes)");
                string failMessage = null;
                bool sawOk = false;
                int code = o.Runner.Run(python, pkg, s, next, delegate(BuildEvent ev)
                {
                    if (ev.Kind == BuildRunner.Fail) failMessage = ev.Text;
                    if (ev.Kind == BuildRunner.Ok) sawOk = true;
                    if (o.OnEvent != null) o.OnEvent(ev);
                });
                // Whatever happens next (a failure, a mismatch the user cancels: both remove work\next), the build's
                // result stays in the state folder for the support zip.
                KeepCopy(resultJson, lastResult, o);
                if (code != 0 || !sawOk)
                {
                    int shown = code != 0 ? code : 1;
                    string msg = failMessage ?? (code == 0 ? "the build ended without a result line" : null);
                    Abort(s, pocExisted, o);
                    return Failed(BuildRunner.Describe(shown, msg, s, m), shown);
                }

                List<string> diffs = CompareOutputs(resultJson, m);
                if (diffs.Count > 0)
                {
                    string text = "The build finished, but its output differs from the expected one: "
                        + string.Join("; ", diffs.ToArray()) + ". Install anyway (unverified), or cancel?";
                    if (!o.ConfirmMismatch(text))
                    {
                        Abort(s, pocExisted, o);
                        InstallResult c = Failed("Cancelled: " + string.Join("; ", diffs.ToArray()) + ".", 0);
                        c.Cancelled = true;
                        return c;
                    }
                    o.Report("Installing unverified output: " + string.Join("; ", diffs.ToArray()));
                }

                AssembleInstallTree(next, pkg, inst, m, o);
                File.WriteAllText(Path.Combine(next, BuildOkName), "");
            }
            catch (Exception e)
            {
                Exception inner = Unwrap(e);
                Abort(s, pocExisted, o);
                return Failed(DescribeException(inner, s, m), 1);
            }
            try { return Swap(s, m, o); }
            catch (Exception e) { return Failed(DescribeException(Unwrap(e), s, m), 1); }
        }

        static Exception Unwrap(Exception e)
        {
            while (e is AggregateException && e.InnerException != null) e = ((AggregateException)e).Flatten().InnerException;
            return e;
        }

        static string DescribeException(Exception e, Settings s, Manifest m)
        {
            if (e is IOException)
            {
                int hr = System.Runtime.InteropServices.Marshal.GetHRForException(e);
                if (hr == unchecked((int)0x80070070) || hr == unchecked((int)0x80070027))
                    return BuildRunner.Describe(3, e.Message, s, m);
            }
            if (e is InstallException || e is HashMismatchException || e is UnsafeZipException) return e.Message;
            return "Install failed: " + e.Message + " Please make a support zip and send it to the mod's author.";
        }

        // Removes the staging area after a failed or cancelled install; a first install also removes the folders it made.
        static void Abort(Settings s, bool pocExisted, InstallOptions o)
        {
            try { if (Directory.Exists(s.Next)) DeleteTree(s.Next); }
            catch (Exception e) { o.Report("could not remove " + s.Next + ": " + e.Message); }
            if (!pocExisted)
            {
                RemoveIfEmpty(s.Work);
                RemoveIfEmpty(s.Poc);
            }
        }

        static void KeepCopy(string src, string dst, InstallOptions o)
        {
            try
            {
                if (!File.Exists(src)) return;
                Directory.CreateDirectory(Path.GetDirectoryName(dst));
                File.Copy(src, dst, true);
            }
            catch (Exception e) { o.Report("could not copy " + src + " to " + dst + ": " + e.Message); }
        }

        static string GetPackage(Settings s, Manifest m, InstallOptions o)
        {
            string zip;
            if (!string.IsNullOrEmpty(s.DevPackage))
            {
                zip = Path.GetFullPath(s.DevPackage);
                if (!File.Exists(zip)) throw new InstallException("--dev-package: " + zip + " does not exist.");
            }
            else
            {
                string name = "pikes-peak-" + Regex.Replace(m.Mod.Version, "[^0-9A-Za-z._-]", "_") + ".zip";
                zip = Path.Combine(s.State, "downloads", name);
                if (!(File.Exists(zip) && Precheck.HashIn(Sha256File.Of(zip), new string[] { m.Mod.PackageSha256 })))
                {
                    o.Report("Downloading the package");
                    Downloader d = o.Downloader ?? new Downloader(new HttpClientHandler());
                    d.DownloadVerified(new Uri(m.Mod.PackageUrl), m.Mod.PackageSha256, zip, null).Wait();
                }
            }
            string h = Sha256File.Of(zip);
            if (!Precheck.HashIn(h, new string[] { m.Mod.PackageSha256 }))
                throw new HashMismatchException("The package " + zip + " is not the published one (SHA-256 " + h
                    + ", expected " + m.Mod.PackageSha256 + ").");
            return zip;
        }

        static string GetPython(Settings s, Manifest m, InstallOptions o)
        {
            if (!string.IsNullOrEmpty(s.DevPython))
            {
                string exe = Path.GetFullPath(s.DevPython);
                if (!File.Exists(exe)) throw new InstallException("--dev-python: " + exe + " does not exist.");
                return exe;
            }
            string rt = Path.Combine(s.State, "python");
            if (PythonRuntime.IsReady(rt, m.Python)) return Path.Combine(rt, "python.exe");
            o.Report("Getting Python");
            if (Directory.Exists(rt)) DeleteTree(rt); // an older or unfinished runtime: start clean
            Downloader d = o.Downloader ?? new Downloader(new HttpClientHandler());
            return PythonRuntime.Assemble(m.Python, Path.Combine(s.State, "python_downloads"), rt, d).Result;
        }

        // Read only after "RESULT ok": names each archive whose hash differs from the manifest.
        static List<string> CompareOutputs(string resultJson, Manifest m)
        {
            if (!File.Exists(resultJson)) throw new InstallException("The build reported success but wrote no build-result.json.");
            IDictionary d = new JavaScriptSerializer().DeserializeObject(File.ReadAllText(resultJson, Encoding.UTF8)) as IDictionary;
            if (d == null) throw new InstallException("build-result.json is not a JSON object.");
            List<string> diffs = new List<string>();
            Check(diffs, "stage archive (pikes\\usa__pikes_peak.nefs)", d["stage"] as string, m.Mod.StageSha256);
            Check(diffs, "frontend archive (pikes_frontend.nefs)", d["frontend"] as string, m.Mod.FrontendSha256);
            Check(diffs, "gravel overlay (pikes\\usa__pikes_peak_gravel.nefs)", d.Contains("gravel") ? d["gravel"] as string : null,
                  m.Mod.GravelSha256);
            return diffs;
        }

        static void Check(List<string> diffs, string what, string got, string want)
        {
            if (got == null) throw new InstallException("The build reported success but made no " + what + ".");
            if (!string.Equals(got, want, StringComparison.OrdinalIgnoreCase))
                diffs.Add("the " + what + " has SHA-256 " + got + ", expected " + want);
        }

        // Lays out next\install exactly as the install folder will look: the build outputs plus the package's files.
        static void AssembleInstallTree(string next, string pkg, string inst, Manifest m, InstallOptions o)
        {
            Directory.CreateDirectory(Path.Combine(inst, "pikes"));
            MoveRequired(Path.Combine(next, @"pikes\usa__pikes_peak.nefs"), Path.Combine(inst, @"pikes\usa__pikes_peak.nefs"));
            MoveRequired(Path.Combine(next, "pikes_frontend.nefs"), Path.Combine(inst, "pikes_frontend.nefs"));
            MoveRequired(Path.Combine(next, @"pikes\usa__pikes_peak_gravel.nefs"), Path.Combine(inst, @"pikes\usa__pikes_peak_gravel.nefs"));
            foreach (string f in MenuFiles)
                if (!File.Exists(Path.Combine(next, "menu", f)))
                    throw new InstallException("The build reported success but made no menu\\" + f + ".");
            Directory.Move(Path.Combine(next, "menu"), Path.Combine(inst, "menu"));
            MoveRequired(Path.Combine(next, "build-result.json"), Path.Combine(inst, "build-result.json"));
            foreach (string e in Directory.GetFileSystemEntries(pkg))
            {
                string name = Path.GetFileName(e);
                if (IsReserved(name) || Exists(Path.Combine(inst, name)))
                {
                    o.Report("package entry " + name + " skipped (the install makes its own)");
                    continue;
                }
                MoveEntry(e, Path.Combine(inst, name));
            }
            string dll = Path.Combine(inst, @"plugin\" + Settings.DllName);
            if (!File.Exists(dll)) throw new InstallException("The package has no plugin\\" + Settings.DllName + ".");
            if (!Precheck.HashIn(Sha256File.Of(dll), m.PluginSha256))
                throw new InstallException("The package's plugin is not one the manifest lists.");
        }

        static void MoveRequired(string src, string dst)
        {
            if (!File.Exists(src)) throw new InstallException("The build reported success but made no " + Path.GetFileName(src) + ".");
            File.Move(src, dst);
        }

        static bool IsReserved(string name)
        {
            foreach (string r in Reserved) if (string.Equals(r, name, StringComparison.OrdinalIgnoreCase)) return true;
            return false;
        }

        // ---- swap ----

        public static InstallResult Swap(Settings s, Manifest m, InstallOptions options)
        {
            return Swap(s, m, options, null);
        }

        // only != null: a partial swap (Repair) that replaces just those top-level entries of the install folder and
        // keeps the rest of the record (and the plugin dll) as it is.
        public static InstallResult Swap(Settings s, Manifest m, InstallOptions options, string[] only)
        {
            InstallOptions o = Defaults(options);
            string poc = s.Poc, next = s.Next, old = s.Old, dll = s.DllPath;
            string inst = Path.Combine(next, "install");
            if (!File.Exists(Path.Combine(next, BuildOkName)) || !Directory.Exists(inst))
                return Failed("There is no finished build to install in " + next + ".", 1);

            bool told = false;
            while (o.Probe.GameRunning())
            {
                if (!told) { o.Report(WaitMessage); told = true; }
                o.Sleep(o.PollMs);
            }

            string reason;
            if (!FolderIsOurs(s, out reason))
                return Failed(poc + " was not installed by this app (" + reason + "); nothing was changed.", 1);
            if (Precheck.IsForeignDll(dll, m))
                return Failed(dll + " belongs to another mod; nothing was changed.", 1);
            if (File.Exists(s.Journal))
            {
                List<string> errors = Rollback(s);
                if (errors.Count > 0)
                    return Failed("An earlier install was interrupted and could not be undone: " + string.Join("; ", errors.ToArray()), 1);
            }

            InstallRecord before = LoadRecord(s, o.Report);
            if (only != null && before == null)
                return Failed("There is no install record, so nothing can be repaired.", 1);
            List<string> newNames = new List<string>();
            foreach (string e in Directory.GetFileSystemEntries(inst)) newNames.Add(Path.GetFileName(e));
            bool keepIni = File.Exists(Path.Combine(poc, IniName));
            // Old top-level entries: what the record lists inside poc (entries outside the target are refused) and
            // whatever the new install replaces.
            List<string> oldNames = new List<string>();
            if (before != null && only == null)
            {
                foreach (OwnedFile f in before.Files)
                {
                    if (SamePath(f.Path, dll)) continue;
                    if (!IsInside(poc, f.Path))
                    {
                        o.Report("ignoring a recorded file outside " + poc + ": " + f.Path);
                        continue;
                    }
                    string rel = Path.GetFullPath(f.Path).Substring(poc.TrimEnd((char)92).Length + 1);
                    AddName(oldNames, rel.Split((char)92)[0]);
                }
            }
            if (only != null) foreach (string n in only) AddName(oldNames, n);
            foreach (string n in newNames) AddName(oldNames, n);
            oldNames.RemoveAll(delegate(string n) { return IsReserved(n) || (keepIni && string.Equals(n, IniName, StringComparison.OrdinalIgnoreCase)); });

            try
            {
                if (Directory.Exists(old)) DeleteTree(old); // left by an earlier, completed install
                Directory.CreateDirectory(old);
                foreach (string n in oldNames)
                {
                    string src = Path.Combine(poc, n);
                    if (!Exists(src)) continue;
                    Journal(s, "move", src, Path.Combine(old, n));
                    MoveEntry(src, Path.Combine(old, n));
                }
                foreach (string n in newNames)
                {
                    if (IsReserved(n)) continue;
                    if (keepIni && string.Equals(n, IniName, StringComparison.OrdinalIgnoreCase)) continue;
                    string dst = Path.Combine(poc, n);
                    Journal(s, "move", Path.Combine(inst, n), dst);
                    MoveEntry(Path.Combine(inst, n), dst);
                }
                InstallRecord r = new InstallRecord();
                if (only == null)
                {
                    string backupDll = "";
                    if (File.Exists(dll))
                    {
                        backupDll = Path.Combine(old, Settings.DllName);
                        File.Copy(dll, backupDll, true);
                    }
                    Journal(s, "dll", dll, backupDll);
                    File.Copy(Path.Combine(poc, @"plugin\" + Settings.DllName), dll, true);

                    r.ModVersion = m.Mod.Version;
                    foreach (string n in newNames)
                    {
                        if (IsReserved(n)) continue;
                        AddFiles(r, Path.Combine(poc, n));
                    }
                    if (keepIni) AddFiles(r, Path.Combine(poc, IniName));
                    AddFiles(r, dll);
                }
                else
                {
                    r.ModVersion = before.ModVersion;
                    foreach (OwnedFile f in before.Files)
                    {
                        if (!IsReplaced(poc, f.Path, only)) r.Files.Add(f);
                    }
                    foreach (string n in newNames) AddFiles(r, Path.Combine(poc, n));
                }
                string backupRecord = "";
                if (File.Exists(s.InstalledJson))
                {
                    backupRecord = Path.Combine(old, "installed.json");
                    File.Copy(s.InstalledJson, backupRecord, true);
                }
                Journal(s, "record", s.InstalledJson, backupRecord);
                OwnedFiles.Save(s.InstalledJson, r);
                File.Delete(s.Journal); // the commit point: from here on the new install stands
            }
            catch (Exception e)
            {
                List<string> errors = Rollback(s);
                try { if (errors.Count == 0 && Directory.Exists(old)) DeleteTree(old); }
                catch (Exception) { }
                string msg = "Installing the new files failed: " + Unwrap(e).Message + " ";
                msg += errors.Count == 0 ? "The previous files were put back; the new build stays in " + next + " for another try."
                    : "Some files could not be put back (" + string.Join("; ", errors.ToArray()) + "); restart the app to try again.";
                return Failed(msg, 1);
            }
            foreach (string d in new string[] { old, next })
            {
                try { if (Directory.Exists(d)) DeleteTree(d); }
                catch (Exception e) { o.Report("could not remove " + d + ": " + e.Message); }
            }
            InstallResult ok = new InstallResult();
            ok.Ok = true;
            ok.Message = only == null ? "Pikes Peak " + m.Mod.Version + " is installed." : "The menus were rebuilt.";
            o.Report(ok.Message);
            return ok;
        }

        // True when path lies inside one of the top-level entries (of poc) that a partial swap replaces.
        static bool IsReplaced(string poc, string path, string[] only)
        {
            if (!IsInside(poc, path)) return false;
            string rel = Path.GetFullPath(path).Substring(poc.TrimEnd((char)92).Length + 1);
            string top = rel.Split((char)92)[0];
            foreach (string n in only) if (string.Equals(n, top, StringComparison.OrdinalIgnoreCase)) return true;
            return false;
        }

        static void AddName(List<string> names, string n)
        {
            if (n.Length == 0) return;
            foreach (string x in names) if (string.Equals(x, n, StringComparison.OrdinalIgnoreCase)) return;
            names.Add(n);
        }

        static void AddFiles(InstallRecord r, string path)
        {
            if (File.Exists(path))
            {
                OwnedFile f = new OwnedFile();
                f.Path = Path.GetFullPath(path);
                f.Sha256 = Sha256File.Of(path);
                r.Files.Add(f);
                return;
            }
            if (!Directory.Exists(path)) return;
            List<string> files = new List<string>(Directory.GetFiles(path, "*", SearchOption.AllDirectories));
            files.Sort(StringComparer.OrdinalIgnoreCase);
            foreach (string f in files) AddFiles(r, f);
        }

        // ---- journal and rollback ----

        // Appends one step before it is carried out ("move SRC DST", "dll DEST BACKUP", "record DEST BACKUP").
        static void Journal(Settings s, string kind, string a, string b)
        {
            Directory.CreateDirectory(s.Work);
            File.AppendAllText(s.Journal, kind + "\t" + a + "\t" + b + "\r\n", new UTF8Encoding(false));
        }

        // Undoes the journalled steps, newest first; removes the journal when every step is undone. Returns the errors.
        public static List<string> Rollback(Settings s)
        {
            List<string> errors = new List<string>();
            if (!File.Exists(s.Journal)) return errors;
            string[] lines = File.ReadAllLines(s.Journal, Encoding.UTF8);
            for (int i = lines.Length - 1; i >= 0; i--)
            {
                string[] p = lines[i].Split('\t');
                if (p.Length != 3) continue;
                try
                {
                    // Every path must stay inside the target folder (or the state folder, for installed.json).
                    if (!Allowed(s, p[1]) || (p[2].Length > 0 && !Allowed(s, p[2])))
                        throw new InstallException("journal entry outside the target: " + lines[i]);
                    if (p[0] == "move")
                    {
                        if (Exists(p[2]) && !Exists(p[1]))
                        {
                            Directory.CreateDirectory(Path.GetDirectoryName(p[1]));
                            MoveEntry(p[2], p[1]);
                        }
                    }
                    else if (p[0] == "dll" || p[0] == "record")
                    {
                        if (p[2].Length > 0 && File.Exists(p[2]))
                        {
                            if (!File.Exists(p[1]) || Sha256File.Of(p[1]) != Sha256File.Of(p[2])) File.Copy(p[2], p[1], true);
                        }
                        else if (p[2].Length == 0 && File.Exists(p[1]))
                        {
                            File.SetAttributes(p[1], FileAttributes.Normal);
                            File.Delete(p[1]);
                        }
                    }
                }
                catch (Exception e)
                {
                    errors.Add(e.Message);
                }
            }
            if (errors.Count == 0) File.Delete(s.Journal);
            return errors;
        }

        static bool Allowed(Settings s, string path)
        {
            return IsInside(s.TargetDir, path) || IsInside(s.State, path);
        }

        static bool SamePath(string a, string b)
        {
            try { return string.Equals(Path.GetFullPath(a), Path.GetFullPath(b), StringComparison.OrdinalIgnoreCase); }
            catch (Exception) { return false; }
        }

        // ---- file helpers ----

        static bool Exists(string p) { return File.Exists(p) || Directory.Exists(p); }

        static void MoveEntry(string src, string dst)
        {
            string parent = Path.GetDirectoryName(dst);
            if (!string.IsNullOrEmpty(parent)) Directory.CreateDirectory(parent);
            if (Directory.Exists(src)) Directory.Move(src, dst);
            else File.Move(src, dst);
        }

        // Deletes a folder this app made, clearing read-only attributes; never follows links or junctions out of it.
        public static void DeleteTree(string dir)
        {
            DirectoryInfo d = new DirectoryInfo(dir);
            if (!d.Exists) return;
            if ((d.Attributes & FileAttributes.ReparsePoint) != 0) { d.Delete(); return; }
            foreach (FileInfo f in d.GetFiles())
            {
                if ((f.Attributes & FileAttributes.ReadOnly) != 0) f.Attributes = FileAttributes.Normal;
                f.Delete();
            }
            foreach (DirectoryInfo sub in d.GetDirectories()) DeleteTree(sub.FullName);
            d.Attributes = FileAttributes.Directory;
            d.Delete();
        }

        static void RemoveIfEmpty(string dir)
        {
            try
            {
                if (Directory.Exists(dir) && Directory.GetFileSystemEntries(dir).Length == 0) Directory.Delete(dir);
            }
            catch (Exception) { }
        }
    }
}
