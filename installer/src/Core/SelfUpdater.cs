using System;
using System.Diagnostics;
using System.IO;

namespace PikesPeak
{
    // Replaces the running exe with a newer, already verified one: the running file is renamed to <name>.old.exe (a
    // running exe can be renamed but not overwritten), the new one takes its place and is started; the next start
    // removes the .old.exe.
    public static class SelfUpdater
    {
        public static string OldPath(string exePath)
        {
            return Path.Combine(Path.GetDirectoryName(Path.GetFullPath(exePath)),
                Path.GetFileNameWithoutExtension(exePath) + ".old.exe");
        }

        // Call at start-up; never throws.
        public static void CleanupOld(string exePath)
        {
            try
            {
                string old = OldPath(exePath);
                if (File.Exists(old)) File.Delete(old);
            }
            catch (Exception) { }
        }

        public static void Apply(string exePath, string newExePath)
        {
            Apply(exePath, newExePath,
                delegate(string exe) { Process.Start(exe, SingleInstance.HandOverSwitch); }, // it waits for this copy to end
                delegate() { Environment.Exit(0); });
        }

        // start / exit are injected so tests neither launch anything nor end the process.
        public static void Apply(string exePath, string newExePath, Action<string> start, Action exit)
        {
            string old = OldPath(exePath);
            if (!File.Exists(newExePath)) throw new FileNotFoundException("the new version is missing", newExePath);
            if (File.Exists(old)) File.Delete(old);
            File.Move(exePath, old);
            try
            {
                File.Move(newExePath, exePath);
            }
            catch (Exception)
            {
                File.Move(old, exePath); // put the running exe back
                throw;
            }
            start(exePath);
            exit();
        }
    }
}
