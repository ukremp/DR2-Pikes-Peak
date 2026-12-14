using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;

namespace PikesPeak
{
    // A probe that answers from a list, then keeps answering with the last value.
    public class FakeProbe : IProcessProbe
    {
        readonly bool[] answers;
        public int Calls;
        public FakeProbe(params bool[] answers) { this.answers = answers; }
        public bool GameRunning()
        {
            int i = Calls < answers.Length ? Calls : answers.Length - 1;
            Calls++;
            return answers.Length > 0 && answers[i];
        }
    }

    // Stands in for build_all.py: writes the outputs into ROOT, or fails with an exit code.
    public class FakeRunner : IBuildRunner
    {
        public int Exit;
        public string FailMessage = "";
        public string Stage = "stage v1", Frontend = "frontend v1", Gravel = "gravel v1";
        public string SeenPoc, SeenRoot, SeenPython;
        public int Calls;

        public int Run(string python, string poc, Settings s, string root, Action<BuildEvent> onEvent)
        {
            return Run(python, poc, s, root, null, onEvent);
        }

        public int Run(string python, string poc, Settings s, string root, IList<string> extra, Action<BuildEvent> onEvent)
        {
            Calls++;
            SeenPoc = poc;
            SeenRoot = root;
            SeenPython = python;
            onEvent(BuildRunner.ParseLine("PROGRESS 1 6 extract inputs"));
            Directory.CreateDirectory(Path.Combine(root, "pikes"));
            if (Exit != 0)
            {
                File.WriteAllText(Path.Combine(root, @"pikes\partial.tmp"), "half");
                onEvent(BuildRunner.ParseLine("RESULT fail " + Exit + " " + FailMessage));
                return Exit;
            }
            File.WriteAllText(Path.Combine(root, @"pikes\usa__pikes_peak.nefs"), Stage);
            File.WriteAllText(Path.Combine(root, "pikes_frontend.nefs"), Frontend);
            File.WriteAllText(Path.Combine(root, @"pikes\usa__pikes_peak_gravel.nefs"), Gravel);
            Directory.CreateDirectory(Path.Combine(root, "menu"));
            foreach (string f in new string[] { "screens.bin", "states.bin", "flow.bin", "replace.txt" })
                File.WriteAllText(Path.Combine(root, "menu", f), f + " " + Stage);
            File.WriteAllText(Path.Combine(root, "build-result.json"),
                "{\"stage\": \"" + InstallTests.Sha(Stage) + "\", \"frontend\": \"" + InstallTests.Sha(Frontend) +
                "\", \"gravel\": \"" + InstallTests.Sha(Gravel) + "\"}");
            onEvent(BuildRunner.ParseLine("RESULT ok 12"));
            return 0;
        }
    }

    // Tests.exe acting as python.exe for BuildRunner_RunsProcess: echoes its arguments, then plays the script.
    public static class FakePython
    {
        public static int Run(string[] args)
        {
            string root = null;
            for (int i = 0; i + 1 < args.Length; i++) if (args[i] == "--root") root = args[i + 1];
            StringBuilder sb = new StringBuilder();
            foreach (string a in args) sb.Append(a).Append('\n');
            sb.Append("env PYTHONDONTWRITEBYTECODE=").Append(Environment.GetEnvironmentVariable("PYTHONDONTWRITEBYTECODE")).Append('\n');
            File.WriteAllText(Path.Combine(root, "args.txt"), sb.ToString(), new UTF8Encoding(false));
            Directory.CreateDirectory(Path.Combine(root, "logs"));
            File.WriteAllText(Path.Combine(root, @"logs\build.log"), "child log line\n", new UTF8Encoding(false));
            StreamWriter o = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false));
            StreamWriter e = new StreamWriter(Console.OpenStandardError(), new UTF8Encoding(false));
            int code = 0;
            foreach (string line in File.ReadAllLines(args[2], Encoding.UTF8))
            {
                if (line.StartsWith("exit ")) code = int.Parse(line.Substring(5));
                else if (line.StartsWith("err ")) e.WriteLine(line.Substring(4));
                else o.WriteLine(line);
            }
            o.Flush();
            e.Flush();
            return code;
        }
    }

    public static class InstallTests
    {
        public static string Sha(string s)
        {
            using (System.Security.Cryptography.SHA256 h = System.Security.Cryptography.SHA256.Create())
                return Sha256File.Hex(h.ComputeHash(Encoding.UTF8.GetBytes(s)));
        }

        internal static string TempDir()
        {
            string d = Path.Combine(Path.GetTempPath(), "pikes_inst_" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(d);
            return d;
        }

        internal static void Cleanup(string dir)
        {
            try
            {
                if (!Directory.Exists(dir)) return;
                foreach (string f in Directory.GetFiles(dir, "*", SearchOption.AllDirectories))
                    File.SetAttributes(f, FileAttributes.Normal);
                Directory.Delete(dir, true);
            }
            catch (Exception) { }
        }

        const string PluginV1 = "MZ fake dll -- Pikes Peak plugin E13";
        const string PluginV2 = "MZ fake dll -- Pikes Peak plugin E14";

        // A temp world: two fake games, a target, a state folder and a package zip.
        internal class Env
        {
            public string Root;
            public Settings S;
            public Manifest M;
            public FakeRunner Runner = new FakeRunner();
            public List<string> Reports = new List<string>();
            public List<string> Prompts = new List<string>();
            public bool InstallAnyway;

            public InstallOptions Options(IProcessProbe probe)
            {
                InstallOptions o = new InstallOptions();
                o.Probe = probe;
                o.Runner = Runner;
                o.Report = delegate(string m) { Reports.Add(m); };
                o.ConfirmMismatch = delegate(string m) { Prompts.Add(m); return InstallAnyway; };
                o.PollMs = 0;
                o.Sleep = delegate(int ms) { };
                return o;
            }

            public string Poc { get { return Path.Combine(S.Target, "_pikes_peak_poc"); } }
            public string Dll { get { return Path.Combine(S.Target, "xinput9_1_0.dll"); } }
            public string Installed { get { return Path.Combine(S.StateDir, "installed.json"); } }
        }

        static void WriteZip(string path, string[] names, string[] contents)
        {
            using (ZipArchive z = ZipFile.Open(path, ZipArchiveMode.Create))
            {
                for (int i = 0; i < names.Length; i++)
                {
                    ZipArchiveEntry e = z.CreateEntry(names[i]);
                    using (StreamWriter w = new StreamWriter(e.Open(), new UTF8Encoding(false))) w.Write(contents[i]);
                }
            }
        }

        internal static Env MakeEnv()
        {
            Env e = new Env();
            e.Root = TempDir();
            e.S = new Settings();
            e.S.Dr1 = Path.Combine(e.Root, "DR1");
            e.S.Dr2 = Path.Combine(e.Root, "DR2");
            e.S.Target = Path.Combine(e.Root, "target");
            e.S.StateDir = Path.Combine(e.Root, "state");
            Directory.CreateDirectory(e.S.Dr1);
            Directory.CreateDirectory(e.S.Dr2);
            Directory.CreateDirectory(e.S.Target);
            File.WriteAllText(Path.Combine(e.S.Dr1, "drt.exe"), "dr1 exe");
            File.WriteAllText(Path.Combine(e.S.Dr2, "dirtrally2.exe"), "dr2 exe");
            string zip = Path.Combine(e.Root, "pkg.zip");
            WriteZip(zip,
                new string[] { "source/build_all.py", "plugin/xinput9_1_0.dll", "pikes_plugin.ini", "README.txt" },
                new string[] { "print('fake')\n", PluginV1, "[pikes]\nall_classes=1\n", "readme\n" });
            e.S.DevPackage = zip;
            e.S.DevPython = Path.Combine(e.S.Dr1, "drt.exe"); // any existing file; the fake runner never starts it

            e.M = new Manifest();
            e.M.Schema = 1;
            e.M.Mod = new ModEntry();
            e.M.Mod.Version = "1.0.0";
            e.M.Mod.PackageUrl = "https://example.test/pkg.zip";
            e.M.Mod.PackageSha256 = Sha256File.Of(zip);
            e.M.Mod.StageSha256 = Sha("stage v1");
            e.M.Mod.FrontendSha256 = Sha("frontend v1");
            e.M.Mod.GravelSha256 = Sha("gravel v1");
            e.M.Mod.DiskBytes = 1000;
            e.M.Mod.Minutes = 1;
            e.M.Dr2 = new GameEntry();
            e.M.Dr2.AppId = 690790;
            e.M.Dr2.ExeSha256.Add(Sha("dr2 exe"));
            e.M.Dr1 = new GameEntry();
            e.M.Dr1.AppId = 310560;
            e.M.PluginSha256.Add(Sha(PluginV1));
            e.M.PluginSha256.Add(Sha(PluginV2));
            return e;
        }

        // A finished build in work\next, as Install leaves it before Swap.
        static void StageNext(Env e, string stage, string plugin)
        {
            string next = Path.Combine(e.Poc, @"work\next");
            string inst = Path.Combine(next, "install");
            Directory.CreateDirectory(Path.Combine(inst, "pikes"));
            Directory.CreateDirectory(Path.Combine(inst, "menu"));
            Directory.CreateDirectory(Path.Combine(inst, "plugin"));
            Directory.CreateDirectory(Path.Combine(inst, "source"));
            File.WriteAllText(Path.Combine(next, ".pikes-installer"), "");
            File.WriteAllText(Path.Combine(inst, @"pikes\usa__pikes_peak.nefs"), stage);
            File.WriteAllText(Path.Combine(inst, "pikes_frontend.nefs"), "frontend " + stage);
            File.WriteAllText(Path.Combine(inst, @"menu\screens.bin"), "screens " + stage);
            File.WriteAllText(Path.Combine(inst, @"plugin\xinput9_1_0.dll"), plugin);
            File.WriteAllText(Path.Combine(inst, @"source\build_all.py"), "print('v2')\n");
            File.WriteAllText(Path.Combine(inst, "pikes_plugin.ini"), "[pikes]\nall_classes=1\n");
            File.WriteAllText(Path.Combine(next, "BUILD_OK"), "");
        }

        internal static InstallResult FirstInstall(Env e)
        {
            InstallResult r = StagedInstall.Install(e.S, e.M, e.Options(new FakeProbe(false)));
            Assert.True(r.Ok, "first install succeeds: " + r.Message);
            return r;
        }

        static bool HasProblem(List<Problem> l, ProblemCode c)
        {
            foreach (Problem p in l) if (p.Code == c) return true;
            return false;
        }

        // ---- Precheck ----

        static Func<string, bool> Counter(int[] calls, bool answer)
        {
            return delegate(string d) { calls[0]++; return answer; };
        }

        public static void Gate_RefusedInstallNeverProbes()
        {
            Env e = MakeEnv();
            try
            {
                Directory.CreateDirectory(e.Poc);
                File.WriteAllText(Path.Combine(e.Poc, "README.txt"), "owner's");
                foreach (string action in new string[] { "install", "update" })
                {
                    int[] calls = { 0 };
                    ActionGateResult g = ActionGate.Check(action, e.S, e.M, new FakeProbe(false), Counter(calls, false));
                    Assert.True(g.Refused, action + " refused");
                    Assert.True(HasProblem(g.Problems, ProblemCode.DevFolder), action + " names DevFolder");
                    Assert.Equal(0, calls[0], action + ": no write probe in a refused target");
                    Assert.True(!g.NeedsElevation, action + ": no elevation for a refused target");
                }
                Directory.Delete(e.Poc, true);
                File.WriteAllText(e.Dll, "MZ another mod's proxy dll");
                int[] c2 = { 0 };
                ActionGateResult f = ActionGate.Check("install", e.S, e.M, new FakeProbe(false), Counter(c2, false));
                Assert.True(HasProblem(f.Problems, ProblemCode.ForeignXinput), "foreign dll refused");
                Assert.Equal(0, c2[0], "no write probe with a foreign dll");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Gate_RepairAndUninstallOfAForeignFolderNeverProbe()
        {
            Env e = MakeEnv();
            try
            {
                Directory.CreateDirectory(e.Poc);
                File.WriteAllText(Path.Combine(e.Poc, "README.txt"), "owner's");
                int[] calls = { 0 };
                ActionGateResult r = ActionGate.Check("repair", e.S, e.M, new FakeProbe(false), Counter(calls, false));
                Assert.True(r.Refused, "repair without a record of this target is refused");
                Assert.True(HasProblem(r.Problems, ProblemCode.NotInstalled), "repair names NotInstalled");
                ActionGateResult u = ActionGate.Check("uninstall", e.S, null, new FakeProbe(false), Counter(calls, false));
                Assert.True(!u.Refused, "uninstall still runs (it cleans the state folder only)");
                Assert.True(!u.WritesTarget, "uninstall writes nothing in an unrecorded target");
                Assert.True(!u.NeedsElevation, "so it needs no elevation");
                Assert.Equal(0, calls[0], "no write probe for repair or uninstall of a foreign folder");
            }
            finally { Cleanup(e.Root); }
        }

        // The game holds the dll and the archives open: Uninstall is refused while it runs, before any write probe.
        public static void Gate_UninstallRefusedWhileGameRuns()
        {
            Env e = MakeEnv();
            try
            {
                FirstInstall(e);
                int[] calls = { 0 };
                ActionGateResult g = ActionGate.Check("uninstall", e.S, null, new FakeProbe(true), Counter(calls, true));
                Assert.True(g.Refused, "refused while the game runs");
                Assert.True(HasProblem(g.Problems, ProblemCode.GameRunning), "names GameRunning");
                Assert.Equal(0, calls[0], "no write probe");
                g = ActionGate.Check("uninstall", e.S, null, new FakeProbe(false), Counter(calls, true));
                Assert.True(!g.Refused, "allowed once the game is closed");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Gate_OwnInstallProbesOnce()
        {
            Env e = MakeEnv();
            try
            {
                FirstInstall(e);
                foreach (string action in new string[] { "update", "repair", "uninstall" })
                {
                    int[] calls = { 0 };
                    ActionGateResult g = ActionGate.Check(action, e.S, e.M, new FakeProbe(false), Counter(calls, false));
                    Assert.True(!g.Refused, action + " allowed: " + (g.Refused ? g.Problems[0].Message : ""));
                    Assert.True(g.WritesTarget, action + " writes the target");
                    Assert.Equal(1, calls[0], action + " probes once");
                    Assert.True(g.NeedsElevation, action + " needs elevation when the probe fails");
                    calls[0] = 0;
                    g = ActionGate.Check(action, e.S, e.M, new FakeProbe(false), Counter(calls, true));
                    Assert.True(!g.NeedsElevation, action + " no elevation when writable");
                }
            }
            finally { Cleanup(e.Root); }
        }

        public static void Headless_RefusalNeverProbesTheTarget()
        {
            Env e = MakeEnv();
            try
            {
                Directory.CreateDirectory(e.Poc);
                File.WriteAllText(Path.Combine(e.Poc, "README.txt"), "owner's");
                int probes = 0;
                StringWriter outw = new StringWriter(), errw = new StringWriter();
                int code = HeadlessInstall.Run(e.S, e.M, e.Options(new FakeProbe(false)),
                    delegate(string d) { probes++; return true; }, outw, errw);
                Assert.Equal(1, code, "refused");
                Assert.Equal(0, probes, "no write probe in a refused target");
                Assert.True(errw.ToString().Contains("DevFolder"), "names DevFolder: " + errw);
                Assert.Equal(0, e.Runner.Calls, "no build");
                Assert.Equal(1, Directory.GetFileSystemEntries(e.Poc).Length, "folder untouched");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Headless_InstallsWhenChecksPass()
        {
            Env e = MakeEnv();
            try
            {
                int probes = 0;
                StringWriter outw = new StringWriter(), errw = new StringWriter();
                int code = HeadlessInstall.Run(e.S, e.M, e.Options(new FakeProbe(false)),
                    delegate(string d) { probes++; return true; }, outw, errw);
                Assert.Equal(0, code, "installed: " + errw);
                Assert.Equal(1, probes, "write probe once");
                Assert.True(File.Exists(e.Installed), "record written");
                e.S.Target = Path.Combine(e.Root, "readonly target");
                Directory.CreateDirectory(e.S.Target);
                code = HeadlessInstall.Run(e.S, e.M, e.Options(new FakeProbe(false)),
                    delegate(string d) { return false; }, outw, errw);
                Assert.Equal(2, code, "unwritable target stops");
                Assert.True(!Directory.Exists(Path.Combine(e.S.Target, "_pikes_peak_poc")), "nothing made there");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Precheck_CleanEnvHasNoProblems()
        {
            Env e = MakeEnv();
            try
            {
                List<Problem> l = Precheck.Run(e.S, e.M, new FakeProbe(false));
                Assert.Equal(0, l.Count, "problems in a clean env: " + (l.Count > 0 ? l[0].Message : ""));
            }
            finally { Cleanup(e.Root); }
        }

        public static void Precheck_DevFolderRefused()
        {
            Env e = MakeEnv();
            try
            {
                Directory.CreateDirectory(Path.Combine(e.Poc, "source"));
                File.WriteAllText(Path.Combine(e.Poc, @"source\build_all.py"), "dev");
                List<Problem> l = Precheck.Run(e.S, e.M, new FakeProbe(false));
                Assert.True(HasProblem(l, ProblemCode.DevFolder), "unrecorded folder is refused");
                // A malformed installed.json is "no valid record", never a crash.
                Directory.CreateDirectory(e.S.StateDir);
                File.WriteAllText(e.Installed, "{ not json");
                l = Precheck.Run(e.S, e.M, new FakeProbe(false));
                Assert.True(HasProblem(l, ProblemCode.DevFolder), "malformed record still refuses");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Precheck_RecordedFolderAllowed()
        {
            Env e = MakeEnv();
            try
            {
                FirstInstall(e);
                List<Problem> l = Precheck.Run(e.S, e.M, new FakeProbe(false));
                Assert.True(!HasProblem(l, ProblemCode.DevFolder), "our own install is not a dev folder");
                Assert.True(!HasProblem(l, ProblemCode.ForeignXinput), "our own dll is not foreign");
                // A record for another target does not make this folder ours.
                Env other = MakeEnv();
                try
                {
                    other.S.StateDir = e.S.StateDir;
                    Directory.CreateDirectory(Path.Combine(other.Poc, "source"));
                    File.WriteAllText(Path.Combine(other.Poc, @"source\x.py"), "dev");
                    l = Precheck.Run(other.S, other.M, new FakeProbe(false));
                    Assert.True(HasProblem(l, ProblemCode.DevFolder), "record of another target does not count");
                }
                finally { Cleanup(other.Root); }
            }
            finally { Cleanup(e.Root); }
        }

        // What an uninstall leaves when the plugin's own files could not go, or a first install that stopped early:
        // plugin.log / pikes_plugin.ini and this app's marked staging. Installing over it is allowed.
        public static void Install_OverPluginLeftoversAllowed()
        {
            Env e = MakeEnv();
            try
            {
                Directory.CreateDirectory(e.Poc);
                File.WriteAllText(Path.Combine(e.Poc, "plugin.log"), "old log");
                File.WriteAllText(Path.Combine(e.Poc, "pikes_plugin.ini"), "[pikes]\nlast_time_of_day=2\n");
                string next = Path.Combine(e.Poc, @"work\next");
                Directory.CreateDirectory(next);
                File.WriteAllText(Path.Combine(next, ".pikes-installer"), "");
                Directory.CreateDirectory(Path.Combine(e.Poc, @"work\old"));
                List<Problem> l = Precheck.Run(e.S, e.M, new FakeProbe(false));
                Assert.True(!HasProblem(l, ProblemCode.DevFolder), "leftovers are not a dev folder");
                InstallResult r = StagedInstall.Install(e.S, e.M, e.Options(new FakeProbe(false)));
                Assert.True(r.Ok, "install over the leftovers: " + r.Message);
                Assert.Equal("[pikes]\nlast_time_of_day=2\n", File.ReadAllText(Path.Combine(e.Poc, "pikes_plugin.ini")), "the user's ini kept");
                // Anything else beside them is still somebody else's folder.
                Env f = MakeEnv();
                try
                {
                    Directory.CreateDirectory(f.Poc);
                    File.WriteAllText(Path.Combine(f.Poc, "plugin.log"), "old log");
                    File.WriteAllText(Path.Combine(f.Poc, "notes.txt"), "owner's");
                    Assert.True(HasProblem(Precheck.Run(f.S, f.M, new FakeProbe(false)), ProblemCode.DevFolder), "another file refuses");
                    File.Delete(Path.Combine(f.Poc, "notes.txt"));
                    Directory.CreateDirectory(Path.Combine(f.Poc, @"work\next"));
                    File.WriteAllText(Path.Combine(f.Poc, @"work\next\owner.txt"), "no marker");
                    Assert.True(HasProblem(Precheck.Run(f.S, f.M, new FakeProbe(false)), ProblemCode.DevFolder), "unmarked staging refuses");
                }
                finally { Cleanup(f.Root); }
            }
            finally { Cleanup(e.Root); }
        }

        // The confirm dialog quotes the space the pre-check demands (disk_bytes x 1.2, rounded up) and the manifest's time.
        public static void Precheck_ConfirmTextMatchesTheCheck()
        {
            Manifest m = new Manifest();
            m.Mod = new ModEntry();
            m.Mod.DiskBytes = 13539135086;
            m.Mod.Minutes = 30;
            Assert.Equal(17, Precheck.NeededGb(m), "13.54 GB x 1.2 = 16.25 GB, rounded up");
            Assert.True(Precheck.NeededGb(m) * 1e9 >= m.Mod.DiskBytes * 1.2, "never below what the check demands");
            string t = Precheck.ConfirmText(m, false);
            Assert.True(t.StartsWith("Install "), "install wording: " + t);
            Assert.True(t.Contains("about 17 GB"), "names 17 GB: " + t);
            Assert.True(t.Contains("30 minutes"), "names 30 minutes: " + t);
            Assert.True(Precheck.ConfirmText(m, true).StartsWith("Update "), "update wording");
            m.Mod.DiskBytes = 10000000000;   // exactly 12 GB needed
            Assert.Equal(12, Precheck.NeededGb(m), "a whole figure stays");
        }

        public static void Precheck_ForeignXinputRefused()
        {
            Env e = MakeEnv();
            try
            {
                File.WriteAllText(e.Dll, "MZ another mod's proxy dll");
                List<Problem> l = Precheck.Run(e.S, e.M, new FakeProbe(false));
                Assert.True(HasProblem(l, ProblemCode.ForeignXinput), "foreign dll is refused");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Precheck_OurOldPluginAllowed()
        {
            Env e = MakeEnv();
            try
            {
                // Not in the hash list, but our marker text is inside (an older build of the plugin).
                File.WriteAllBytes(e.Dll, Encoding.ASCII.GetBytes("MZ\0\0 old build -- Pikes Peak plugin E9 \0\0"));
                List<Problem> l = Precheck.Run(e.S, e.M, new FakeProbe(false));
                Assert.True(!HasProblem(l, ProblemCode.ForeignXinput), "old plugin with marker text allowed");
                // In the hash list.
                File.WriteAllText(e.Dll, PluginV2);
                l = Precheck.Run(e.S, e.M, new FakeProbe(false));
                Assert.True(!HasProblem(l, ProblemCode.ForeignXinput), "listed plugin hash allowed");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Precheck_DiskSpace()
        {
            Env e = MakeEnv();
            try
            {
                e.M.Mod.DiskBytes = long.MaxValue / 4;
                List<Problem> l = Precheck.Run(e.S, e.M, new FakeProbe(false));
                Assert.True(HasProblem(l, ProblemCode.DiskSpace), "huge requirement fails");
                e.M.Mod.DiskBytes = 1000;
                l = Precheck.Run(e.S, e.M, new FakeProbe(false));
                Assert.True(!HasProblem(l, ProblemCode.DiskSpace), "tiny requirement passes");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Precheck_GameRunning()
        {
            Env e = MakeEnv();
            try
            {
                List<Problem> l = Precheck.Run(e.S, e.M, new FakeProbe(true));
                Assert.True(HasProblem(l, ProblemCode.GameRunning), "running game reported");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Precheck_GamesMissingOrWrongBuild()
        {
            Env e = MakeEnv();
            try
            {
                File.WriteAllText(Path.Combine(e.S.Dr2, "dirtrally2.exe"), "patched exe");
                File.Delete(Path.Combine(e.S.Dr1, "drt.exe"));
                List<Problem> l = Precheck.Run(e.S, e.M, new FakeProbe(false));
                Assert.True(HasProblem(l, ProblemCode.Dr2WrongBuild), "wrong exe hash");
                Assert.True(HasProblem(l, ProblemCode.Dr1Missing), "DR1 missing");
                File.Delete(Path.Combine(e.S.Dr2, "dirtrally2.exe"));
                l = Precheck.Run(e.S, e.M, new FakeProbe(false));
                Assert.True(HasProblem(l, ProblemCode.Dr2Missing), "DR2 missing");
            }
            finally { Cleanup(e.Root); }
        }

        // ---- BuildRunner ----

        public static void ParseLine_Progress()
        {
            BuildEvent ev = BuildRunner.ParseLine("PROGRESS 3 6 stage trees");
            Assert.Equal("progress", ev.Kind, "kind");
            Assert.Equal(3, ev.Index, "index");
            Assert.Equal(6, ev.Count, "count");
            Assert.Equal("stage", ev.Step, "step");
            Assert.Equal("trees", ev.Text, "text");
            ev = BuildRunner.ParseLine("PROGRESS 4 6 stage roadside objects + lighting\r");
            Assert.Equal("roadside objects + lighting", ev.Text, "text keeps spaces");
        }

        public static void ParseLine_ResultFail()
        {
            BuildEvent ev = BuildRunner.ParseLine("RESULT fail 2 missing game content: Greece (locations\\greece.nefs)");
            Assert.Equal("fail", ev.Kind, "kind");
            Assert.Equal(2, ev.Code, "code");
            Assert.Equal("missing game content: Greece (locations\\greece.nefs)", ev.Text, "message");
            ev = BuildRunner.ParseLine("RESULT ok 504");
            Assert.Equal("ok", ev.Kind, "ok kind");
            Assert.Equal(0, ev.Code, "ok code");
            Assert.Equal("504", ev.Text, "seconds");
            ev = BuildRunner.ParseLine("MENUS stale");
            Assert.Equal("menus", ev.Kind, "menus kind");
            Assert.Equal("stale", ev.Text, "menus text");
        }

        public static void ParseLine_OtherIsNull()
        {
            Assert.True(BuildRunner.ParseLine("hello") == null, "plain text");
            Assert.True(BuildRunner.ParseLine("") == null, "empty");
            Assert.True(BuildRunner.ParseLine(null) == null, "null");
            Assert.True(BuildRunner.ParseLine("PROGRESS x 6 stage trees") == null, "bad index");
            Assert.True(BuildRunner.ParseLine("RESULT fail x boom") == null, "bad code");
            Assert.True(BuildRunner.ParseLine("RESULT maybe") == null, "bad result");
            Assert.True(BuildRunner.ParseLine("PROGRESSIVE 1 2 a b") == null, "prefix only");
        }

        public static void BuildRunner_DescribeExitCodes()
        {
            Env e = MakeEnv();
            try
            {
                Assert.Equal("missing game content: Greece", BuildRunner.Describe(2, "missing game content: Greece", e.S, e.M), "2 verbatim");
                Assert.True(BuildRunner.Describe(3, "disk full", e.S, e.M).StartsWith("The disk is full"), "3 disk full");
                Assert.True(BuildRunner.Describe(3, "disk full", e.S, e.M).Contains("GB free"), "3 free space hint");
                Assert.True(BuildRunner.Describe(4, "running", e.S, e.M).StartsWith("Close DiRT Rally 2.0 and try again"), "4");
                foreach (int c in new int[] { 1, 5 })
                {
                    string d = BuildRunner.Describe(c, "boom here", e.S, e.M);
                    Assert.True(d.StartsWith("Build failed"), c + " build failed");
                    Assert.True(d.Contains("boom here"), c + " message kept");
                    Assert.True(d.Contains("support zip"), c + " support zip");
                }
            }
            finally { Cleanup(e.Root); }
        }

        public static void BuildRunner_QuotesArguments()
        {
            Assert.Equal("plain", BuildRunner.Quote("plain"), "plain");
            Assert.Equal("\"a b\"", BuildRunner.Quote("a b"), "space");
            Assert.Equal("\"dir\\x y\\\\\"", BuildRunner.Quote("dir\\x y\\"), "trailing backslash doubled");
            Assert.Equal("\"a\\\"b\"", BuildRunner.Quote("a\"b"), "quote escaped");
            Assert.Equal("\"\"", BuildRunner.Quote(""), "empty");
        }

        public static void BuildRunner_RunsProcess()
        {
            Env e = MakeEnv();
            try
            {
                string poc = Path.Combine(e.Root, "pkg dir");
                Directory.CreateDirectory(Path.Combine(poc, "source"));
                File.WriteAllText(Path.Combine(poc, @"source\build_all.py"),
                    "PROGRESS 1 2 extract inputs\nnoise line\nerr Traceback: boom\nRESULT fail 3 disque plein é\nexit 3\n",
                    new UTF8Encoding(false));
                e.S.Dr1 = Path.Combine(e.Root, "Dirt Rally é") + "\\";
                string root = Path.Combine(e.Root, "work next");
                List<BuildEvent> evs = new List<BuildEvent>();
                string tests = System.Reflection.Assembly.GetExecutingAssembly().Location;
                int code = new BuildRunner().Run(tests, poc, e.S, root, delegate(BuildEvent ev) { evs.Add(ev); });
                Assert.Equal(3, code, "exit code");
                Assert.Equal(2, evs.Count, "two protocol events");
                Assert.Equal("progress", evs[0].Kind, "progress first");
                Assert.Equal("disque plein é", evs[1].Text, "UTF-8 message");
                string[] args = File.ReadAllText(Path.Combine(root, "args.txt"), Encoding.UTF8).Split('\n');
                Assert.Equal("-X", args[0], "-X");
                Assert.Equal("utf8", args[1], "utf8");
                Assert.Equal(Path.Combine(poc, @"source\build_all.py"), args[2], "script");
                Assert.Equal("--dr1", args[3], "--dr1");
                Assert.Equal(e.S.Dr1, args[4], "dr1 with space, accent and trailing backslash");
                Assert.Equal(e.S.Dr2, args[6], "dr2");
                Assert.Equal(root, args[8], "root");
                Assert.True(Array.IndexOf(args, "env PYTHONDONTWRITEBYTECODE=1") >= 0, "no .pyc in the package");
                string log = File.ReadAllText(Path.Combine(e.S.StateDir, "build.log"), Encoding.UTF8);
                Assert.True(log.Contains("Traceback: boom"), "stderr in build.log");
                Assert.True(log.Contains("noise line"), "stdout in build.log");
                Assert.True(log.Contains("child log line"), "ROOT\\logs\\build.log appended");
            }
            finally { Cleanup(e.Root); }
        }

        // ---- StagedInstall ----

        public static void Install_FirstInstallRecordsFiles()
        {
            Env e = MakeEnv();
            try
            {
                FirstInstall(e);
                Assert.True(e.Runner.SeenRoot.EndsWith(@"_pikes_peak_poc\work\next"), "built with --root work\\next");
                Assert.True(e.Runner.SeenPoc.EndsWith(@"work\next\pkg"), "build ran from the extracted package");
                foreach (string rel in new string[] { @"pikes\usa__pikes_peak.nefs", @"pikes\usa__pikes_peak_gravel.nefs", "pikes_frontend.nefs", @"menu\screens.bin",
                    @"menu\replace.txt", @"plugin\xinput9_1_0.dll", @"source\build_all.py", "pikes_plugin.ini", "build-result.json" })
                    Assert.True(File.Exists(Path.Combine(e.Poc, rel)), "installed " + rel);
                Assert.Equal(Sha(PluginV1), Sha256File.Of(e.Dll), "dll copied to the target");
                Assert.True(!Directory.Exists(Path.Combine(e.Poc, @"work\next")), "work\\next removed");
                Assert.True(!Directory.Exists(Path.Combine(e.Poc, @"work\old")), "work\\old removed");
                InstallRecord r = OwnedFiles.Load(e.Installed);
                Assert.Equal("1.0.0", r.ModVersion, "record version");
                bool sawDll = false, sawStage = false;
                foreach (OwnedFile f in r.Files)
                {
                    Assert.True(File.Exists(f.Path), "recorded file exists: " + f.Path);
                    Assert.Equal(Sha256File.Of(f.Path), f.Sha256, "recorded hash " + f.Path);
                    if (string.Equals(f.Path, e.Dll, StringComparison.OrdinalIgnoreCase)) sawDll = true;
                    if (f.Path.EndsWith(@"pikes\usa__pikes_peak.nefs")) sawStage = true;
                }
                Assert.True(sawDll && sawStage, "record lists the dll and the stage archive");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Install_DiskFullLeavesNoPartialInstall()
        {
            Env e = MakeEnv();
            try
            {
                e.Runner.Exit = 3;
                e.Runner.FailMessage = "disk full: No space left on device";
                InstallResult r = StagedInstall.Install(e.S, e.M, e.Options(new FakeProbe(false)));
                Assert.True(!r.Ok, "install fails");
                Assert.Equal(3, r.ExitCode, "exit code kept");
                Assert.True(r.Message.StartsWith("The disk is full"), "message says the disk is full: " + r.Message);
                Assert.True(!Directory.Exists(Path.Combine(e.Poc, @"work\next")), "no work\\next");
                Assert.True(!File.Exists(e.Installed), "no installed.json");
                Assert.True(!Directory.Exists(e.Poc), "first-install folder removed again");
                Assert.True(!File.Exists(e.Dll), "no dll copied");
                // An update that fails the same way leaves the installed files and record untouched.
                e.Runner.Exit = 0;
                FirstInstall(e);
                string before = File.ReadAllText(e.Installed);
                e.Runner.Exit = 3;
                r = StagedInstall.Install(e.S, e.M, e.Options(new FakeProbe(false)));
                Assert.True(!r.Ok, "update fails");
                Assert.Equal(before, File.ReadAllText(e.Installed), "record unchanged");
                Assert.True(!Directory.Exists(Path.Combine(e.Poc, @"work\next")), "no work\\next after failed update");
                Assert.True(File.Exists(Path.Combine(e.Poc, @"pikes\usa__pikes_peak.nefs")), "old install kept");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Install_ExitCode2MessageVerbatim()
        {
            Env e = MakeEnv();
            try
            {
                e.Runner.Exit = 2;
                e.Runner.FailMessage = "missing game content: Greece (locations\\greece.nefs), Hell (locations\\hell.nefs)";
                InstallResult r = StagedInstall.Install(e.S, e.M, e.Options(new FakeProbe(false)));
                Assert.Equal(e.Runner.FailMessage, r.Message, "build message shown as is");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Install_HashMismatchPrompts()
        {
            Env e = MakeEnv();
            try
            {
                e.Runner.Stage = "stage built on another CPU";
                InstallResult r = StagedInstall.Install(e.S, e.M, e.Options(new FakeProbe(false)));
                Assert.True(!r.Ok && r.Cancelled, "cancelled by default");
                Assert.Equal(1, e.Prompts.Count, "one prompt");
                Assert.True(e.Prompts[0].Contains("stage"), "prompt names the stage archive: " + e.Prompts[0]);
                Assert.True(!e.Prompts[0].Contains("frontend"), "frontend matched, not named");
                Assert.True(!e.Prompts[0].Contains("gravel"), "gravel overlay matched, not named");
                Assert.True(!Directory.Exists(Path.Combine(e.Poc, @"work\next")), "no work\\next after cancel");
                Assert.True(!File.Exists(e.Installed), "no record after cancel");
                e.InstallAnyway = true;
                r = StagedInstall.Install(e.S, e.M, e.Options(new FakeProbe(false)));
                Assert.True(r.Ok, "install anyway works: " + r.Message);
                Assert.True(File.Exists(e.Installed), "record written");
            }
            finally { Cleanup(e.Root); }
        }

        // Cancel (the default) on a mismatch removes work\next, but the build's result stays in the state folder for
        // the support zip.
        public static void Install_MismatchCancelKeepsBuildResult()
        {
            Env e = MakeEnv();
            try
            {
                e.Runner.Stage = "stage built on another CPU";
                InstallResult r = StagedInstall.Install(e.S, e.M, e.Options(new FakeProbe(false)));
                Assert.True(!r.Ok && r.Cancelled, "cancelled by default");
                string kept = Path.Combine(e.S.StateDir, StagedInstall.LastBuildResultName);
                Assert.True(File.Exists(kept), "last-build-result.json is in the state folder");
                Assert.True(File.ReadAllText(kept).Contains(Sha("stage built on another CPU")), "with the mismatching hash");
                string desktop = Path.Combine(e.Root, "Desktop");
                string zip = SupportZip.Create(desktop, e.S.StateDir, e.Poc);
                using (ZipArchive z = ZipFile.OpenRead(zip))
                {
                    ZipArchiveEntry en = z.GetEntry(StagedInstall.LastBuildResultName);
                    Assert.True(en != null, "the support zip carries it");
                    using (StreamReader rd = new StreamReader(en.Open()))
                        Assert.True(rd.ReadToEnd().Contains(Sha("stage built on another CPU")), "its content");
                }
                // A build that failed without a result leaves no stale one behind.
                e.Runner.Exit = 1;
                e.Runner.FailMessage = "broke";
                r = StagedInstall.Install(e.S, e.M, e.Options(new FakeProbe(false)));
                Assert.True(!r.Ok, "failed");
                Assert.True(!File.Exists(kept), "the earlier build's result is not presented as this one's");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Install_PackageHashChecked()
        {
            Env e = MakeEnv();
            try
            {
                e.M.Mod.PackageSha256 = Sha("another package");
                InstallResult r = StagedInstall.Install(e.S, e.M, e.Options(new FakeProbe(false)));
                Assert.True(!r.Ok, "wrong package refused");
                Assert.Equal(0, e.Runner.Calls, "no build");
                Assert.True(!Directory.Exists(e.Poc), "nothing left");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Install_RefusedByPrecheck()
        {
            Env e = MakeEnv();
            try
            {
                Directory.CreateDirectory(e.Poc);
                File.WriteAllText(Path.Combine(e.Poc, "README.txt"), "owner's");
                InstallResult r = StagedInstall.Install(e.S, e.M, e.Options(new FakeProbe(false)));
                Assert.True(!r.Ok, "refused");
                Assert.True(HasProblem(r.Problems, ProblemCode.DevFolder), "DevFolder problem");
                Assert.Equal(0, e.Runner.Calls, "no build");
                Assert.Equal(1, Directory.GetFileSystemEntries(e.Poc).Length, "folder untouched");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Start_RemovesUnfinishedNext()
        {
            Env e = MakeEnv();
            try
            {
                FirstInstall(e);
                InstallRecord before = OwnedFiles.Load(e.Installed);
                string next = Path.Combine(e.Poc, @"work\next");
                Directory.CreateDirectory(Path.Combine(next, "pikes"));
                File.WriteAllText(Path.Combine(next, ".pikes-installer"), "");
                File.WriteAllText(Path.Combine(next, @"pikes\half.nefs"), "half");
                StagedInstall.OnStart(e.S);
                Assert.True(!Directory.Exists(next), "unfinished work\\next removed");
                foreach (OwnedFile f in before.Files)
                    Assert.Equal(f.Sha256, Sha256File.Of(f.Path), "installed file untouched " + f.Path);
                // A finished one (BUILD_OK) stays for Swap.
                StageNext(e, "stage v2", PluginV2);
                StagedInstall.OnStart(e.S);
                Assert.True(File.Exists(Path.Combine(next, "BUILD_OK")), "finished work\\next kept");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Start_LeavesForeignFolder()
        {
            Env e = MakeEnv();
            try
            {
                string next = Path.Combine(e.Poc, @"work\next");
                Directory.CreateDirectory(next);
                File.WriteAllText(Path.Combine(next, "owner.txt"), "owner's file");
                StagedInstall.OnStart(e.S);
                Assert.True(File.Exists(Path.Combine(next, "owner.txt")), "unrecorded folder without our marker untouched");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Swap_RefusesWhileGameRuns()
        {
            Env e = MakeEnv();
            try
            {
                FirstInstall(e);
                StageNext(e, "stage v2", PluginV2);
                e.M.Mod.Version = "1.1.0";
                FakeProbe probe = new FakeProbe(true, true, false);
                InstallResult r = StagedInstall.Swap(e.S, e.M, e.Options(probe));
                Assert.True(r.Ok, "swap completes: " + r.Message);
                Assert.Equal(3, probe.Calls, "polled until the game closed");
                Assert.True(e.Reports.Contains("Close DiRT Rally 2.0 to finish"), "wait message reported");
                Assert.Equal("stage v2", File.ReadAllText(Path.Combine(e.Poc, @"pikes\usa__pikes_peak.nefs")), "new stage in");
                Assert.Equal(Sha(PluginV2), Sha256File.Of(e.Dll), "new dll in");
                Assert.Equal("1.1.0", OwnedFiles.Load(e.Installed).ModVersion, "record updated");
                Assert.True(!File.Exists(Path.Combine(e.Poc, "build-result.json")), "file only the old version had is gone");
                Assert.True(!Directory.Exists(Path.Combine(e.Poc, @"work\next")), "work\\next removed");
                Assert.True(!Directory.Exists(Path.Combine(e.Poc, @"work\old")), "work\\old removed");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Swap_KeepsUserPluginIni()
        {
            Env e = MakeEnv();
            try
            {
                FirstInstall(e);
                File.WriteAllText(Path.Combine(e.Poc, "pikes_plugin.ini"), "[pikes]\nall_classes=0\n");
                StageNext(e, "stage v2", PluginV2);
                InstallResult r = StagedInstall.Swap(e.S, e.M, e.Options(new FakeProbe(false)));
                Assert.True(r.Ok, "swap ok: " + r.Message);
                Assert.Equal("[pikes]\nall_classes=0\n", File.ReadAllText(Path.Combine(e.Poc, "pikes_plugin.ini")), "user's ini kept");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Swap_RestoresOldOnFailure()
        {
            Env e = MakeEnv();
            try
            {
                FirstInstall(e);
                string before = File.ReadAllText(e.Installed);
                StageNext(e, "stage v2", PluginV2);
                File.SetAttributes(e.Dll, FileAttributes.ReadOnly); // the dll copy into the target fails
                InstallResult r = StagedInstall.Swap(e.S, e.M, e.Options(new FakeProbe(false)));
                Assert.True(!r.Ok, "swap fails");
                Assert.Equal(before, File.ReadAllText(e.Installed), "installed.json unchanged");
                Assert.Equal("stage v1", File.ReadAllText(Path.Combine(e.Poc, @"pikes\usa__pikes_peak.nefs")), "old stage back");
                Assert.True(File.Exists(Path.Combine(e.Poc, "build-result.json")), "old-only file back");
                Assert.Equal(Sha(PluginV1), Sha256File.Of(e.Dll), "old dll in place");
                foreach (OwnedFile f in OwnedFiles.Load(e.Installed).Files)
                    Assert.Equal(f.Sha256, Sha256File.Of(f.Path), "old file intact " + f.Path);
                Assert.True(!File.Exists(Path.Combine(e.Poc, @"work\pikes-swap.journal")), "journal cleared after rollback");
                Assert.Equal("stage v2", File.ReadAllText(Path.Combine(e.Poc, @"work\next\install\pikes\usa__pikes_peak.nefs")),
                    "new build kept in work\\next for a retry");
                File.SetAttributes(e.Dll, FileAttributes.Normal);
                r = StagedInstall.Swap(e.S, e.M, e.Options(new FakeProbe(false)));
                Assert.True(r.Ok, "retry succeeds: " + r.Message);
                Assert.Equal(Sha(PluginV2), Sha256File.Of(e.Dll), "new dll after retry");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Swap_RecoversInterruptedSwapOnStart()
        {
            Env e = MakeEnv();
            try
            {
                FirstInstall(e);
                StageNext(e, "stage v2", PluginV2);
                // Simulate a crash after the old stage folder went to work\old and the new one moved in.
                string old = Path.Combine(e.Poc, @"work\old");
                Directory.CreateDirectory(old);
                string journal = Path.Combine(e.Poc, @"work\pikes-swap.journal");
                string pocPikes = Path.Combine(e.Poc, "pikes");
                string oldPikes = Path.Combine(old, "pikes");
                string newPikes = Path.Combine(e.Poc, @"work\next\install\pikes");
                File.AppendAllText(journal, "move\t" + pocPikes + "\t" + oldPikes + "\r\n");
                Directory.Move(pocPikes, oldPikes);
                File.AppendAllText(journal, "move\t" + newPikes + "\t" + pocPikes + "\r\n");
                Directory.Move(newPikes, pocPikes);
                StagedInstall.OnStart(e.S);
                Assert.Equal("stage v1", File.ReadAllText(Path.Combine(e.Poc, @"pikes\usa__pikes_peak.nefs")), "old stage restored");
                Assert.True(File.Exists(Path.Combine(newPikes, "usa__pikes_peak.nefs")), "new stage back in work\\next");
                Assert.True(!File.Exists(journal), "journal cleared");
            }
            finally { Cleanup(e.Root); }
        }

        public static void Swap_IgnoresRecordEntriesOutsideTarget()
        {
            Env e = MakeEnv();
            string outside = TempDir();
            try
            {
                FirstInstall(e);
                string victim = Path.Combine(outside, "precious.txt");
                File.WriteAllText(victim, "not ours");
                InstallRecord r = OwnedFiles.Load(e.Installed);
                OwnedFile bad = new OwnedFile();
                bad.Path = victim;
                bad.Sha256 = Sha256File.Of(victim);
                r.Files.Add(bad);
                OwnedFile dotdot = new OwnedFile();
                dotdot.Path = Path.Combine(e.Poc, @"..\..\" + Path.GetFileName(outside) + @"\precious.txt");
                dotdot.Sha256 = bad.Sha256;
                r.Files.Add(dotdot);
                OwnedFiles.Save(e.Installed, r);
                StageNext(e, "stage v2", PluginV2);
                InstallResult res = StagedInstall.Swap(e.S, e.M, e.Options(new FakeProbe(false)));
                Assert.True(res.Ok, "swap ok: " + res.Message);
                Assert.True(File.Exists(victim), "file outside the target untouched");
                foreach (OwnedFile f in OwnedFiles.Load(e.Installed).Files)
                    Assert.True(!f.Path.Contains("precious"), "outside entry not carried into the new record");
            }
            finally { Cleanup(e.Root); Cleanup(outside); }
        }

        // ---- OwnedFiles / runtime marker / elevation / settings ----

        public static void OwnedFiles_TryLoadMalformed()
        {
            string d = TempDir();
            try
            {
                string p = Path.Combine(d, "installed.json");
                string reason;
                Assert.True(OwnedFiles.TryLoad(p, out reason) == null && reason == null, "missing file: null, no reason");
                foreach (string bad in new string[] { "{ not json", "[1,2]", "{\"mod_version\": \"1\", \"files\": [{\"sha256\": \"AA\"}]}",
                    "{\"files\": []}", "{\"mod_version\": 5, \"files\": []}" })
                {
                    File.WriteAllText(p, bad);
                    InstallRecord r = OwnedFiles.TryLoad(p, out reason);
                    Assert.True(r == null, "malformed record rejected: " + bad);
                    Assert.True(!string.IsNullOrEmpty(reason), "reason given: " + bad);
                }
                File.WriteAllText(p, "{\"mod_version\": \"1.0.0\", \"files\": [{\"path\": \"x.txt\", \"sha256\": \"AB\"}]}");
                Assert.Equal(1, OwnedFiles.TryLoad(p, out reason).Files.Count, "valid record loads");
            }
            finally { Cleanup(d); }
        }

        public static void Runtime_ReadyMarker()
        {
            string t = TempDir();
            try
            {
                string cache = Path.Combine(t, "cache");
                Directory.CreateDirectory(cache);
                string zip = Path.Combine(cache, "python-3.12.0-embed-amd64.zip");
                WriteZip(zip, new string[] { "python.exe", "python312._pth" }, new string[] { "MZ", "python312.zip\r\n" });
                RuntimeFile f = new RuntimeFile();
                f.Name = "python-3.12.0-embed-amd64.zip";
                f.Kind = "python";
                f.Url = "https://example.test/x";
                f.Sha256 = Sha256File.Of(zip);
                List<RuntimeFile> files = new List<RuntimeFile>();
                files.Add(f);
                string rt = Path.Combine(t, "py");
                Directory.CreateDirectory(rt);
                File.WriteAllText(Path.Combine(rt, "python.exe"), "MZ");
                Assert.True(!PythonRuntime.IsReady(rt, files), "python.exe alone is not ready");
                PythonRuntime.Assemble(files, cache, rt, new Downloader(new FakeHandler("unused"))).Wait();
                Assert.True(PythonRuntime.IsReady(rt, files), "ready after Assemble");
                RuntimeFile g = new RuntimeFile();
                g.Name = "numpy-2.3.5-cp312-win_amd64.whl";
                g.Kind = "wheel";
                g.Url = "https://example.test/y";
                g.Sha256 = Sha("numpy");
                files.Add(g);
                Assert.True(!PythonRuntime.IsReady(rt, files), "another file list is not ready");
                // A failed Assemble clears the marker.
                try { PythonRuntime.Assemble(files, cache, rt, new Downloader(new FakeHandler("wrong bytes"))).Wait(); }
                catch (Exception) { }
                files.RemoveAt(1);
                Assert.True(!PythonRuntime.IsReady(rt, files), "marker removed by a failed Assemble");
            }
            finally { Cleanup(t); }
        }

        public static void Elevation_CanWrite()
        {
            string d = TempDir();
            string denied = Path.Combine(d, "denied");
            Directory.CreateDirectory(denied);
            SecurityIdentifier me = WindowsIdentity.GetCurrent().User;
            FileSystemAccessRule rule = new FileSystemAccessRule(me,
                FileSystemRights.CreateFiles | FileSystemRights.WriteData | FileSystemRights.AppendData,
                AccessControlType.Deny);
            try
            {
                Assert.True(Elevation.CanWrite(d), "temp folder writable");
                Assert.True(Elevation.CanWrite(Path.Combine(d, @"not\yet")), "missing folder: nearest existing parent");
                Assert.Equal(0, Directory.GetFiles(d).Length, "probe file removed");
                DirectorySecurity sec = Directory.GetAccessControl(denied);
                sec.AddAccessRule(rule);
                Directory.SetAccessControl(denied, sec);
                Assert.True(!Elevation.CanWrite(denied), "denied folder not writable");
            }
            finally
            {
                try
                {
                    DirectorySecurity sec = Directory.GetAccessControl(denied);
                    sec.RemoveAccessRule(rule);
                    Directory.SetAccessControl(denied, sec);
                }
                catch (Exception) { }
                Cleanup(d);
            }
        }

        public static void Settings_FromArgs()
        {
            Func<int, string> find = delegate(int id) { return id == 690790 ? @"games\DR2" : (id == 310560 ? @"games\DR1" : null); };
            Settings s = Settings.FromArgs(new string[] { "--install" }, find);
            Assert.Equal(@"games\DR2", s.Dr2, "dr2 found");
            Assert.Equal(@"games\DR1", s.Dr1, "dr1 found");
            Assert.Equal(@"games\DR2", s.Target, "target defaults to dr2");
            Assert.True(s.DevPackage == null && s.DevPython == null, "no dev switches");
            s = Settings.FromArgs(new string[] { "--dev-target", @"scratch\target", "--dev-package", "p.zip", "--dev-python", "py.exe", "--install" }, find);
            Assert.Equal(@"scratch\target", s.Target, "dev target");
            Assert.Equal("p.zip", s.DevPackage, "dev package");
            Assert.Equal("py.exe", s.DevPython, "dev python");
            Assert.Throws<ArgumentException>(delegate { Settings.FromArgs(new string[] { "--dev-target" }, find); });
        }
    }
}
