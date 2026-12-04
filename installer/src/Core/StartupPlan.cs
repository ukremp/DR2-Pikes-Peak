using System;
using System.Collections.Generic;

namespace PikesPeak
{
    // What the window knows after its start-up checks.
    public class StartupInput
    {
        public Manifest Manifest;        // null when it could not be fetched or read
        public string ManifestError;
        public InstallRecord Record;     // installed.json, or null
        public string Poc;               // the install folder of the current target, or null when no game was found
        public bool? MenusStale;         // null = not checked
        public string MenusError;        // the check itself failed
        public bool HasDr2, HasDr1;
        public string AppVersion;        // this exe's version
    }

    // What to show and offer, decided from a StartupInput. Pure: MainForm only displays it. It never offers to
    // finish a leftover work\next build: the only ways to change the install are a full Install/Update (which
    // rebuilds) and Repair.
    public class StartupPlan
    {
        public bool Installed, Offline, UpdateAvailable, AppUpdateAvailable;
        public bool DllLeft;                 // not installed, but the record still lists the plugin dll
        public string Status;                // "Not installed" or "Installed: version ..."
        public string InstallLabel;          // "Install" or "Update"
        public bool CanInstall, CanRepair, CanPlay, CanUninstall;
        public string Notice;                // offline message (names GitHub), or null
        public string RepairOffer;           // offer Repair at start, or null
        public List<string> Warnings = new List<string>();   // red lines

        public static StartupPlan Build(StartupInput i)
        {
            StartupPlan p = new StartupPlan();
            Manifest m = i.Manifest;
            p.Offline = m == null;
            p.Installed = i.Record != null && !string.IsNullOrEmpty(i.Poc) && StagedInstall.RecordsFolder(i.Record, i.Poc);
            // Only the plugin dll is left of an install (an uninstall could not remove it): Uninstall stays offered.
            p.DllLeft = !p.Installed && i.Record != null && !string.IsNullOrEmpty(i.Poc) && StagedInstall.RecordsTarget(i.Record, i.Poc);
            p.UpdateAvailable = p.Installed && m != null && Maintenance.UpdateAvailable(i.Record, m);

            if (p.Installed)
            {
                p.Status = "Installed: version " + i.Record.ModVersion;
                if (m != null && p.UpdateAvailable) p.Status += " (version " + m.Mod.Version + " is available)";
                else if (m != null) p.Status += " (up to date)";
            }
            else if (p.DllLeft) p.Status = "Not installed (the plugin " + Settings.DllName + " is still in the game folder; Uninstall removes it)";
            else p.Status = "Not installed";

            p.InstallLabel = p.Installed ? "Update" : "Install";
            p.CanInstall = m != null && i.HasDr2 && (!p.Installed || p.UpdateAvailable);
            p.CanRepair = p.Installed && m != null;
            p.CanUninstall = p.Installed || p.DllLeft;   // the record holds what Uninstall needs; no GitHub
            p.CanPlay = p.Installed;

            if (m == null)
                p.Notice = "Could not reach GitHub to check for updates (" + (i.ManifestError ?? "no answer") + "). "
                    + (p.Installed ? "You can still play. " : "")
                    + "Install, Update and Repair need the connection; try again later.";

            if (!i.HasDr2) p.Warnings.Add("DiRT Rally 2.0 was not found. Use Change to pick its folder.");
            if (!i.HasDr1) p.Warnings.Add("DiRT Rally was not found. Use Change to pick its folder; the build needs its Pikes Peak files.");

            if (p.Installed && i.MenusStale == true)
                p.RepairOffer = "The game's menu files have changed since the menus were built (for example after another menu mod "
                    + "was installed). Repair rebuilds the menus in a few seconds and replaces everything in the menu folder of "
                    + "the install. Repair now?";
            if (p.Installed && !string.IsNullOrEmpty(i.MenusError))
                p.Warnings.Add("Could not check whether the menus are current: " + i.MenusError);

            Version have, want;
            if (m != null && m.App != null && !string.IsNullOrEmpty(m.App.Url) && !string.IsNullOrEmpty(m.App.Sha256)
                && Version.TryParse(i.AppVersion ?? "", out have) && Version.TryParse(m.App.Version ?? "", out want))
                p.AppUpdateAvailable = want > have;
            return p;
        }
    }
}
