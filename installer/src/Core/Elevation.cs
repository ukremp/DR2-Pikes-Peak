using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;

namespace PikesPeak
{
    public static class Elevation
    {
        // True when this process can create a file in dir (or, if dir does not exist yet, in its nearest existing parent).
        public static bool CanWrite(string dir)
        {
            if (string.IsNullOrEmpty(dir)) return false;
            string d;
            try { d = Path.GetFullPath(dir); }
            catch (Exception) { return false; }
            while (d != null && !Directory.Exists(d)) d = Path.GetDirectoryName(d);
            if (d == null) return false;
            string probe = Path.Combine(d, ".pikes-write-test-" + Guid.NewGuid().ToString("N"));
            try
            {
                using (FileStream fs = new FileStream(probe, FileMode.CreateNew, FileAccess.Write, FileShare.None, 1, FileOptions.DeleteOnClose))
                    fs.WriteByte(0);
                return true;
            }
            catch (UnauthorizedAccessException) { return false; }
            catch (IOException) { return false; }
            catch (System.Security.SecurityException) { return false; }
        }

        // Starts this exe again through UAC ("runas") with args; false when the user declines the prompt.
        public static bool RelaunchElevated(string args)
        {
            string exe;
            using (Process me = Process.GetCurrentProcess()) exe = me.MainModule.FileName;
            ProcessStartInfo psi = new ProcessStartInfo(exe, args);
            psi.UseShellExecute = true;
            psi.Verb = "runas";
            try
            {
                using (Process.Start(psi)) { }
                return true;
            }
            catch (Win32Exception)
            {
                return false;
            }
        }
    }
}
