using System;
using System.Collections.Generic;

namespace PikesPeak
{
    public class ActionGateResult
    {
        public List<Problem> Problems = new List<Problem>();
        public bool WritesTarget;     // the action will change files in the target folder
        public bool NeedsElevation;   // it will, and this process cannot write there
        public bool Refused { get { return Problems.Count > 0; } }
    }

    // Decides, before anything is written, whether an action may run and whether it needs elevation. The refusals come
    // first, so a refused target (the owner's development folder, a foreign dll, a running game, a folder this app did
    // not install) is never written to, not even by the write probe. The window and the headless install both use it.
    public static class ActionGate
    {
        // action: install | update | repair | uninstall. m may be null for uninstall (offline).
        public static ActionGateResult Check(string action, Settings s, Manifest m, IProcessProbe probe, Func<string, bool> canWrite)
        {
            ActionGateResult g = new ActionGateResult();
            switch (action)
            {
                case "install":
                case "update":
                    g.Problems = Precheck.Run(s, m, probe);
                    g.WritesTarget = true;
                    break;
                case "repair":
                    if (!s.HasTarget || !StagedInstall.RecordsFolder(StagedInstall.LoadRecord(s, null), s.Poc))
                        g.Problems.Add(new Problem(ProblemCode.NotInstalled, "There is no install of this app in "
                            + (s.HasTarget ? s.Poc : "the game folder") + ", so there is nothing to repair."));
                    g.WritesTarget = true;
                    break;
                case "uninstall":
                    // The running game holds the dll and the archives open: they could not be removed.
                    if (probe != null && probe.GameRunning())
                        g.Problems.Add(new Problem(ProblemCode.GameRunning, "DiRT Rally 2.0 is running. Close it and try again."));
                    // Without a record of this target (its folder or its dll), Uninstall only cleans the app's state folder.
                    g.WritesTarget = s.HasTarget && StagedInstall.RecordsTarget(StagedInstall.LoadRecord(s, null), s.Poc);
                    break;
                default:
                    throw new ArgumentException("unknown action " + action);
            }
            if (g.Refused || !g.WritesTarget || !s.HasTarget) return g;
            g.NeedsElevation = !canWrite(s.TargetDir);
            return g;
        }
    }
}
