using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;

namespace PikesPeak
{
    public class UnsafeZipException : Exception
    {
        public UnsafeZipException(string m) : base(m) { }
    }

    public static class SafeZip
    {
        public static void ExtractInside(string zipPath, string targetDir)
        {
            string root = Path.GetFullPath(targetDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            string prefix = root + Path.DirectorySeparatorChar;
            using (ZipArchive zip = ZipFile.OpenRead(zipPath))
            {
                // Validate every entry before writing anything.
                List<string> dests = new List<string>();
                foreach (ZipArchiveEntry e in zip.Entries)
                {
                    string name = e.FullName;
                    string full;
                    try
                    {
                        if (name.Length > 0 && (name[0] == '/' || name[0] == '\\') || Path.IsPathRooted(name))
                            throw new UnsafeZipException("zip entry has an absolute path: " + name);
                        full = Path.GetFullPath(Path.Combine(root, name));
                    }
                    catch (ArgumentException)
                    {
                        throw new UnsafeZipException("zip entry has an invalid path: " + name);
                    }
                    catch (NotSupportedException)
                    {
                        throw new UnsafeZipException("zip entry has an invalid path: " + name);
                    }
                    if (!full.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) && !string.Equals(full, root, StringComparison.OrdinalIgnoreCase))
                        throw new UnsafeZipException("zip entry escapes the target folder: " + name);
                    dests.Add(full);
                }
                Directory.CreateDirectory(root);
                int i = 0;
                foreach (ZipArchiveEntry e in zip.Entries)
                {
                    string full = dests[i++];
                    char last = e.FullName.Length > 0 ? e.FullName[e.FullName.Length - 1] : ' ';
                    if (last == '/' || last == '\\')
                    {
                        Directory.CreateDirectory(full);
                        continue;
                    }
                    Directory.CreateDirectory(Path.GetDirectoryName(full));
                    e.ExtractToFile(full, true);
                }
            }
        }
    }
}
