using System;
using System.Collections.Generic;
using System.Text;

namespace PikesPeak
{
    // The window's command line: --manifest FILE (a local manifest instead of GitHub's), --dev-target DIR, the
    // action switches (--install, --update, --repair, --uninstall) and --elevated. --dev-runtime, --dev-package and
    // --dev-python are read elsewhere (Settings, PythonRuntime) but travel through a relaunch unchanged.
    public class AppArgs
    {
        public static readonly string[] Actions = { "install", "update", "repair", "uninstall" };

        // Dr1/Dr2/Target/State are what an elevated relaunch is given: exactly the folders and state folder the user
        // had, so the elevated copy never works from another account's %LOCALAPPDATA%.
        public string ManifestPath, DevTarget, Dr1, Dr2, Target, State;
        public bool Elevated;
        public string Action;   // one of Actions, or null

        // A switch that takes a value but has none is an error (ArgumentException).
        public static AppArgs Parse(string[] args)
        {
            AppArgs a = new AppArgs();
            for (int i = 0; i < args.Length; i++)
            {
                string x = args[i];
                if (x == "--elevated") a.Elevated = true;
                else if (x == "--manifest") a.ManifestPath = Value(args, ref i);
                else if (x == "--dev-target") a.DevTarget = Value(args, ref i);
                else if (x == "--dr1") a.Dr1 = Value(args, ref i);
                else if (x == "--dr2") a.Dr2 = Value(args, ref i);
                else if (x == "--target") a.Target = Value(args, ref i);
                else if (x == "--state") a.State = Value(args, ref i);
                else if (IsAction(x)) a.Action = x.Substring(2);
            }
            return a;
        }

        static bool IsAction(string x)
        {
            return x.StartsWith("--") && Array.IndexOf(Actions, x.Substring(2)) >= 0;
        }

        static string Value(string[] args, ref int i)
        {
            if (i + 1 >= args.Length || args[i + 1].StartsWith("--")) throw new ArgumentException(args[i] + " needs a value");
            i++;
            return args[i];
        }

        // Applies the explicit folders over what was found: whatever was passed is used as given.
        public void ApplyTo(Settings s)
        {
            if (Dr1 != null) s.Dr1 = Dr1;
            if (Dr2 != null) s.Dr2 = Dr2;
            if (Target != null) s.Target = Target;
            if (State != null) s.StateDir = State;
        }

        public static string RelaunchLine(string[] args, string action)
        {
            return RelaunchLine(args, action, null, null, null, null);
        }

        static readonly string[] ValueSwitches = { "--dr1", "--dr2", "--target", "--state" };

        // The command line for the elevated copy: the same switches, minus any action, --elevated and old folder
        // switches, plus this action, --elevated and the chosen folders (DR1, DR2, target) and state folder.
        // Quoted for the Microsoft C runtime.
        public static string RelaunchLine(string[] args, string action, string dr1, string dr2, string target, string state)
        {
            List<string> keep = new List<string>();
            for (int i = 0; i < args.Length; i++)
            {
                string x = args[i];
                if (x == "--elevated" || IsAction(x)) continue;
                if (Array.IndexOf(ValueSwitches, x) >= 0) { i++; continue; }
                keep.Add(x);
            }
            keep.Add("--" + action);
            keep.Add("--elevated");
            Add(keep, "--dr1", dr1);
            Add(keep, "--dr2", dr2);
            Add(keep, "--target", target);
            Add(keep, "--state", state);
            StringBuilder sb = new StringBuilder();
            foreach (string k in keep)
            {
                if (sb.Length > 0) sb.Append(' ');
                sb.Append(BuildRunner.Quote(k));
            }
            return sb.ToString();
        }

        static void Add(List<string> l, string name, string value)
        {
            if (string.IsNullOrEmpty(value)) return;
            l.Add(name);
            l.Add(value);
        }
    }
}
