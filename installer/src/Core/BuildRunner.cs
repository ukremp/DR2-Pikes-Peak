using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;

namespace PikesPeak
{
    // One protocol line of build_all.py. Kind: "progress" (Index of Count, Step, Text), "ok" (Text = seconds),
    // "fail" (Code, Text = message) or "menus" (Text = ok | stale).
    public class BuildEvent
    {
        public string Kind;
        public int Index, Count, Code;
        public string Step, Text;
    }

    public interface IBuildRunner
    {
        int Run(string python, string poc, Settings s, string root, Action<BuildEvent> onEvent);
        // With extra build_all.py arguments (for example --steps menus, --check-menus).
        int Run(string python, string poc, Settings s, string root, IList<string> extra, Action<BuildEvent> onEvent);
    }

    public class BuildRunner : IBuildRunner
    {
        // Name of the log file in <State> (the start-up menu check uses its own so a failed install's build.log survives).
        public string LogFileName = "build.log";

        public const string Progress = "progress", Ok = "ok", Fail = "fail", Menus = "menus";

        // null for any line that is not part of the protocol.
        public static BuildEvent ParseLine(string line)
        {
            if (line == null) return null;
            line = line.TrimEnd('\r', '\n');
            string rest;
            if (Take(line, "PROGRESS ", out rest))
            {
                string[] p = rest.Split(new char[] { ' ' }, 4);
                BuildEvent e = new BuildEvent();
                if (p.Length < 3 || !int.TryParse(p[0], out e.Index) || !int.TryParse(p[1], out e.Count) || p[2].Length == 0)
                    return null;
                e.Kind = Progress;
                e.Step = p[2];
                e.Text = p.Length > 3 ? p[3] : "";
                return e;
            }
            if (Take(line, "RESULT ", out rest))
            {
                string[] p = rest.Split(new char[] { ' ' }, 3);
                BuildEvent e = new BuildEvent();
                if (p[0] == "ok" && p.Length >= 2)
                {
                    e.Kind = Ok;
                    e.Text = rest.Substring(3);
                    return e;
                }
                if (p[0] == "fail" && p.Length >= 2 && int.TryParse(p[1], out e.Code))
                {
                    e.Kind = Fail;
                    e.Text = p.Length > 2 ? p[2] : "";
                    return e;
                }
                return null;
            }
            if (line == "MENUS ok" || line == "MENUS stale")
            {
                BuildEvent e = new BuildEvent();
                e.Kind = Menus;
                e.Text = line.Substring(6);
                return e;
            }
            return null;
        }

        static bool Take(string line, string prefix, out string rest)
        {
            rest = null;
            if (!line.StartsWith(prefix, StringComparison.Ordinal)) return false;
            rest = line.Substring(prefix.Length);
            return true;
        }

        // The user's message for a build exit code (2: build_all's own message, verbatim).
        public static string Describe(int exit, string message, Settings s, Manifest m)
        {
            switch (exit)
            {
                case 0:
                    return "Build finished.";
                case 2:
                    return string.IsNullOrEmpty(message) ? "Build failed with exit code 2 but gave no message. "
                        + "Please make a support zip and send it to the mod's author." : message;
                case 3:
                    return "The disk is full. " + Precheck.FreeSpaceText(s.HasTarget ? s.TargetDir : s.State, m) + ".";
                case 4:
                    return "Close DiRT Rally 2.0 and try again.";
                default:
                    return "Build failed: " + (string.IsNullOrEmpty(message) ? "no message" : message) + " (exit code " + exit
                        + "). Please make a support zip and send it to the mod's author.";
            }
        }

        // Quotes one argument for the Microsoft C runtime's command-line parser (which python.exe uses).
        public static string Quote(string a)
        {
            if (a == null) a = "";
            if (a.Length > 0 && a.IndexOfAny(new char[] { ' ', '\t', '"', '\n', '\v' }) < 0) return a;
            StringBuilder sb = new StringBuilder("\"");
            int slashes = 0;
            foreach (char c in a)
            {
                if (c == (char)92) { slashes++; continue; }
                if (c == '"')
                {
                    sb.Append((char)92, slashes * 2 + 1);
                    sb.Append('"');
                }
                else
                {
                    sb.Append((char)92, slashes);
                    sb.Append(c);
                }
                slashes = 0;
            }
            sb.Append((char)92, slashes * 2);
            sb.Append('"');
            return sb.ToString();
        }

        public int Run(string python, string poc, Settings s, string root, Action<BuildEvent> onEvent)
        {
            return Run(python, poc, s, root, null, onEvent);
        }

        // Runs poc\source\build_all.py --dr1 --dr2 --root [extra]; returns its exit code. Every output line, stderr and
        // ROOT\logs\build.log go to <State>\build.log (kept when ROOT is deleted after a failure).
        public int Run(string python, string poc, Settings s, string root, IList<string> extra, Action<BuildEvent> onEvent)
        {
            Directory.CreateDirectory(root);
            List<string> a = new List<string>();
            a.Add("-X");
            a.Add("utf8");
            a.Add(Path.Combine(poc, "source", "build_all.py"));
            a.Add("--dr1");
            a.Add(s.Dr1);
            a.Add("--dr2");
            a.Add(s.Dr2);
            a.Add("--root");
            a.Add(root);
            if (extra != null) a.AddRange(extra);
            StringBuilder cmd = new StringBuilder();
            foreach (string x in a)
            {
                if (cmd.Length > 0) cmd.Append(' ');
                cmd.Append(Quote(x));
            }

            ProcessStartInfo psi = new ProcessStartInfo(python, cmd.ToString());
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            psi.RedirectStandardOutput = true;
            psi.RedirectStandardError = true;
            psi.StandardOutputEncoding = new UTF8Encoding(false);
            psi.StandardErrorEncoding = new UTF8Encoding(false);
            psi.WorkingDirectory = root;
            psi.EnvironmentVariables["PYTHONUTF8"] = "1";
            psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            psi.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
            psi.EnvironmentVariables.Remove("PYTHONHOME");
            psi.EnvironmentVariables.Remove("PYTHONPATH");

            Directory.CreateDirectory(s.State);
            string logPath = Path.Combine(s.State, LogFileName);
            int code;
            using (StreamWriter raw = new StreamWriter(logPath, false, new UTF8Encoding(false)))
            {
                TextWriter log = TextWriter.Synchronized(raw);
                log.WriteLine("build started " + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss"));
                log.WriteLine("command: " + Quote(python) + " " + cmd);
                using (Process p = new Process())
                {
                    p.StartInfo = psi;
                    p.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e)
                    {
                        if (e.Data != null) log.WriteLine("stderr: " + e.Data);
                    };
                    p.Start();
                    p.BeginErrorReadLine();
                    string line;
                    while ((line = p.StandardOutput.ReadLine()) != null)
                    {
                        log.WriteLine(line);
                        BuildEvent ev = ParseLine(line);
                        if (ev != null && onEvent != null) onEvent(ev);
                    }
                    p.WaitForExit();
                    code = p.ExitCode;
                }
                log.WriteLine("exit code " + code);
                string child = Path.Combine(root, @"logs\build.log");
                if (File.Exists(child))
                {
                    log.WriteLine("---- " + child + " ----");
                    try { log.Write(File.ReadAllText(child, Encoding.UTF8)); }
                    catch (IOException e) { log.WriteLine("(not readable: " + e.Message + ")"); }
                }
                log.Flush();
            }
            return code;
        }
    }
}
