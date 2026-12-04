using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

namespace PikesPeak
{
    public class Settings
    {
        public const string PocName = "_pikes_peak_poc";
        public const string DllName = "xinput9_1_0.dll";
        public const int Dr2AppId = 690790;
        public const int Dr1AppId = 310560;

        // Target receives _pikes_peak_poc\ and xinput9_1_0.dll: normally Dr2, set apart by --dev-target.
        // DevPackage / DevPython (--dev-package / --dev-python) are for development only.
        public string Dr1, Dr2, Target, DevPackage, DevPython;
        // The app's state folder (installed.json, build.log, the Python runtime); null = %LOCALAPPDATA%\PikesPeakInstaller.
        public string StateDir;

        public static string DefaultStateDir()
        {
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "PikesPeakInstaller");
        }

        public string State { get { return string.IsNullOrEmpty(StateDir) ? DefaultStateDir() : StateDir; } }
        public string TargetDir { get { return string.IsNullOrEmpty(Target) ? Dr2 : Target; } }
        public bool HasTarget { get { return !string.IsNullOrEmpty(TargetDir); } }
        public string Poc { get { return Path.Combine(Path.GetFullPath(TargetDir), PocName); } }
        public string DllPath { get { return Path.Combine(Path.GetFullPath(TargetDir), DllName); } }
        public string InstalledJson { get { return Path.Combine(State, "installed.json"); } }
        public string Work { get { return Path.Combine(Poc, "work"); } }
        public string Next { get { return Path.Combine(Work, "next"); } }
        public string Old { get { return Path.Combine(Work, "old"); } }
        public string Journal { get { return Path.Combine(Work, StagedInstall.JournalName); } }

        // Finds the games through Steam; --dev-target / --dev-package / --dev-python override the defaults.
        public static Settings FromArgs(string[] args, Func<int, string> findGame)
        {
            Settings s = new Settings();
            s.Dr2 = findGame(Dr2AppId);
            s.Dr1 = findGame(Dr1AppId);
            s.Target = Value(args, "--dev-target");
            if (s.Target == null) s.Target = s.Dr2;
            s.DevPackage = Value(args, "--dev-package");
            s.DevPython = Value(args, "--dev-python");
            return s;
        }

        static string Value(string[] args, string name)
        {
            int i = Array.IndexOf(args, name);
            if (i < 0) return null;
            if (i + 1 >= args.Length || args[i + 1].StartsWith("--"))
                throw new ArgumentException(name + " needs a value");
            return args[i + 1];
        }

        // The game's folder through the Steam registry key, libraryfolders.vdf and the app manifest; null if not found.
        public static string FindGame(int appId)
        {
            try
            {
                string steam = SteamLocator.SteamPath();
                if (steam == null) return null;
                List<string> libs = new List<string>();
                libs.Add(steam);
                string vdf = Path.Combine(steam, @"steamapps\libraryfolders.vdf");
                if (File.Exists(vdf)) libs.AddRange(SteamLocator.LibraryFolders(File.ReadAllText(vdf, Encoding.UTF8)));
                return SteamLocator.FindGame(appId, libs);
            }
            catch (Exception)
            {
                return null;
            }
        }
    }

    public enum ProblemCode { GameRunning, Dr2Missing, Dr2WrongBuild, Dr1Missing, DiskSpace, ForeignXinput, DevFolder, NotInstalled }

    public class Problem
    {
        public ProblemCode Code;
        public string Message;

        public Problem(ProblemCode code, string message)
        {
            Code = code;
            Message = message;
        }

        public override string ToString() { return Code + ": " + Message; }
    }

    public interface IProcessProbe
    {
        bool GameRunning();
    }

    public class GameProcessProbe : IProcessProbe
    {
        public bool GameRunning()
        {
            Process[] ps = Process.GetProcessesByName("dirtrally2");
            foreach (Process p in ps) p.Dispose();
            return ps.Length > 0;
        }
    }

    public static class Precheck
    {
        public const string PluginMarker = "Pikes Peak plugin";
        public const double SpaceFactor = 1.2;   // the build's peak use plus a margin

        // The free space the check demands (disk_bytes x 1.2), in whole GB rounded up.
        public static int NeededGb(Manifest m)
        {
            return (int)Math.Ceiling(Math.Round(m.Mod.DiskBytes * SpaceFactor / 1e9, 6));
        }

        // The question before Install / Update: the same space figure as the check, and the manifest's time (a
        // slower PC's).
        public static string ConfirmText(Manifest m, bool update)
        {
            return (update ? "Update" : "Install") + " builds Pikes Peak from your own copies of the games. It needs about "
                + NeededGb(m) + " GB of free disk space while it builds and takes up to about " + m.Mod.Minutes
                + " minutes. Do not start DiRT Rally 2.0 meanwhile. Continue?";
        }

        public static List<Problem> Run(Settings s, Manifest m, IProcessProbe probe)
        {
            List<Problem> list = new List<Problem>();
            if (probe != null && probe.GameRunning())
                list.Add(new Problem(ProblemCode.GameRunning, "DiRT Rally 2.0 is running. Close it and try again."));

            string exe = string.IsNullOrEmpty(s.Dr2) ? null : Path.Combine(s.Dr2, "dirtrally2.exe");
            if (exe == null || !File.Exists(exe))
            {
                list.Add(new Problem(ProblemCode.Dr2Missing, exe == null
                    ? "DiRT Rally 2.0 was not found through Steam. Choose its folder."
                    : "DiRT Rally 2.0 was not found in " + s.Dr2 + " (there is no dirtrally2.exe). Choose its folder."));
            }
            else
            {
                string why = null;
                try
                {
                    if (!HashIn(Sha256File.Of(exe), m.Dr2.ExeSha256))
                        why = "This DiRT Rally 2.0 is not the supported build (its dirtrally2.exe is not the known version). "
                            + "Let Steam update or verify the game, then try again.";
                }
                catch (IOException e) { why = "dirtrally2.exe could not be read: " + e.Message; }
                catch (UnauthorizedAccessException e) { why = "dirtrally2.exe could not be read: " + e.Message; }
                if (why != null) list.Add(new Problem(ProblemCode.Dr2WrongBuild, why));
            }

            if (string.IsNullOrEmpty(s.Dr1) || !File.Exists(Path.Combine(s.Dr1, "drt.exe")))
                list.Add(new Problem(ProblemCode.Dr1Missing, (string.IsNullOrEmpty(s.Dr1)
                    ? "DiRT Rally was not found through Steam."
                    : "DiRT Rally was not found in " + s.Dr1 + " (there is no drt.exe).")
                    + " Pikes Peak is built from DiRT Rally's own files, so it must be installed. Choose its folder."));

            if (!s.HasTarget) return list;

            long free = FreeBytes(s.TargetDir);
            if (free >= 0 && free < m.Mod.DiskBytes * SpaceFactor)
                list.Add(new Problem(ProblemCode.DiskSpace, "Not enough free disk space: " + FreeSpaceText(s.TargetDir, m) + "."));

            if (IsForeignDll(s.DllPath, m))
                list.Add(new Problem(ProblemCode.ForeignXinput, s.DllPath + " belongs to another mod. Pikes Peak needs that file "
                    + "name, so remove the other mod (or that file) first; this app does not replace it."));

            string reason;
            if (Directory.Exists(s.Poc) && !StagedInstall.FolderIsOurs(s, out reason))
                list.Add(new Problem(ProblemCode.DevFolder, s.Poc + " was not installed by this app (" + reason + "). It is left "
                    + "untouched; move it away, or install into another folder."));
            return list;
        }

        public static bool HashIn(string hash, IEnumerable<string> list)
        {
            if (hash == null || list == null) return false;
            foreach (string h in list) if (string.Equals(h, hash, StringComparison.OrdinalIgnoreCase)) return true;
            return false;
        }

        // True when the dll exists, its hash is not a published plugin's and it does not carry our marker text.
        public static bool IsForeignDll(string path, Manifest m)
        {
            if (!File.Exists(path)) return false;
            if (HashIn(Sha256File.Of(path), m.PluginSha256)) return false;
            byte[] data = File.ReadAllBytes(path);
            return !Contains(data, Encoding.ASCII.GetBytes(PluginMarker)) && !Contains(data, Encoding.Unicode.GetBytes(PluginMarker));
        }

        static bool Contains(byte[] data, byte[] pat)
        {
            for (int i = 0; i + pat.Length <= data.Length; i++)
            {
                int j = 0;
                while (j < pat.Length && data[i + j] == pat[j]) j++;
                if (j == pat.Length) return true;
            }
            return false;
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern bool GetDiskFreeSpaceEx(string dir, out ulong freeToCaller, out ulong total, out ulong totalFree);

        // Free bytes for this user on the volume holding dir (or its nearest existing parent); -1 if unknown.
        public static long FreeBytes(string dir)
        {
            try
            {
                string d = Path.GetFullPath(dir);
                while (d != null && !Directory.Exists(d)) d = Path.GetDirectoryName(d);
                if (d == null) return -1;
                ulong free, total, totalFree;
                if (!GetDiskFreeSpaceEx(d, out free, out total, out totalFree)) return -1;
                return free > long.MaxValue ? long.MaxValue : (long)free;
            }
            catch (Exception)
            {
                return -1;
            }
        }

        public static string FreeSpaceText(string dir, Manifest m)
        {
            long free = FreeBytes(dir);
            string root;
            try { root = Path.GetPathRoot(Path.GetFullPath(dir)); }
            catch (Exception) { root = dir; }
            string need = NeededGb(m) + " GB needed while it builds";
            if (free < 0) return "about " + need + " on " + root;
            return root + " has " + Gb(free) + " GB free, about " + need;
        }

        static string Gb(double bytes)
        {
            return (bytes / 1e9).ToString("0.0", System.Globalization.CultureInfo.InvariantCulture);
        }
    }
}
