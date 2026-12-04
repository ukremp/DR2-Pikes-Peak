using System;
using System.IO;
using System.IO.Compression;

namespace PikesPeak
{
    // The support zip for the mod author: six small text files, nothing else (never pikes_plugin.ini, never a
    // game or archive file).
    public static class SupportZip
    {
        public static string FileName(DateTime now)
        {
            return "PikesPeak-support-" + now.ToString("yyyyMMdd-HHmm") + ".zip";
        }

        // app.log, build.log, installed.json and last-build-result.json (the last build's result, kept when the
        // install was cancelled or failed) come from stateDir; build-result.json and plugin.log from poc.
        public static string Create(string desktop, string stateDir, string poc)
        {
            string zip = Path.Combine(desktop, FileName(DateTime.Now));
            string[][] files = new string[][]
            {
                new string[] { "app.log", Path.Combine(stateDir, "app.log") },
                new string[] { "build.log", Path.Combine(stateDir, "build.log") },
                new string[] { "build-result.json", Path.Combine(poc, "build-result.json") },
                new string[] { "installed.json", Path.Combine(stateDir, "installed.json") },
                new string[] { StagedInstall.LastBuildResultName, Path.Combine(stateDir, StagedInstall.LastBuildResultName) },
                new string[] { "plugin.log", Path.Combine(poc, "plugin.log") }
            };
            Directory.CreateDirectory(desktop);
            if (File.Exists(zip)) File.Delete(zip);
            using (ZipArchive z = ZipFile.Open(zip, ZipArchiveMode.Create))
            {
                foreach (string[] f in files)
                {
                    if (!File.Exists(f[1])) continue;
                    ZipArchiveEntry e = z.CreateEntry(f[0]);
                    // plugin.log may be open in the game: read it without asking for exclusive access.
                    using (FileStream src = new FileStream(f[1], FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
                    using (Stream dst = e.Open())
                        src.CopyTo(dst);
                }
            }
            return zip;
        }
    }
}
