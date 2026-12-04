using System;
using System.IO;

namespace PikesPeak
{
    // The headless --install (development): pre-checks first, so a refused target (the owner's development folder,
    // a foreign dll, a running game) is never written to, not even by the write probe.
    public static class HeadlessInstall
    {
        // 0 installed; 1 refused, failed or cancelled; 2 the target is not writable.
        public static int Run(Settings s, Manifest m, InstallOptions o, Func<string, bool> canWrite, TextWriter output, TextWriter error)
        {
            output.WriteLine("DiRT Rally 2.0: " + (s.Dr2 ?? "(not found)"));
            output.WriteLine("DiRT Rally:     " + (s.Dr1 ?? "(not found)"));
            output.WriteLine("Target:         " + (s.HasTarget ? s.TargetDir : "(none)"));
            output.WriteLine("State folder:   " + s.State);
            if (o.Probe == null) o.Probe = new GameProcessProbe();
            ActionGateResult g = ActionGate.Check("install", s, m, o.Probe, canWrite);
            foreach (Problem p in g.Problems) error.WriteLine(p.Code + ": " + p.Message);
            if (g.Refused) return 1;
            if (g.NeedsElevation)
            {
                error.WriteLine("cannot write to " + s.TargetDir + " (run elevated; the window does this itself)");
                return 2;
            }
            foreach (string note in StagedInstall.OnStart(s)) output.WriteLine(note);
            if (o.Report == null) o.Report = delegate(string msg) { output.WriteLine(msg); };
            InstallResult r = StagedInstall.Install(s, m, o);
            foreach (Problem p in r.Problems) error.WriteLine(p.Code + ": " + p.Message);
            if (r.Problems.Count == 0) (r.Ok ? output : error).WriteLine(r.Message);
            return r.Ok ? 0 : 1;
        }
    }
}
