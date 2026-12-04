using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.Win32;

namespace PikesPeak
{
    public static class SteamLocator
    {
        static readonly Regex PathLine = new Regex("\"path\"\\s+\"((?:[^\"\\\\]|\\\\.)*)\"", RegexOptions.IgnoreCase);
        static readonly Regex InstallDirLine = new Regex("\"installdir\"\\s+\"((?:[^\"\\\\]|\\\\.)*)\"", RegexOptions.IgnoreCase);

        static string Unescape(string s)
        {
            return s.Replace("\\\\", "\\").Replace("\\\"", "\"");
        }

        public static List<string> LibraryFolders(string vdfText)
        {
            List<string> result = new List<string>();
            foreach (Match m in PathLine.Matches(vdfText))
            {
                string p = Unescape(m.Groups[1].Value);
                if (p.Length > 0) result.Add(p);
            }
            return result;
        }

        public static string FindGame(int appId, IEnumerable<string> libraries)
        {
            foreach (string lib in libraries)
            {
                string acf = Path.Combine(lib, "steamapps", "appmanifest_" + appId + ".acf");
                if (!File.Exists(acf)) continue;
                Match m = InstallDirLine.Match(File.ReadAllText(acf, Encoding.UTF8));
                if (!m.Success) continue;
                return Path.Combine(lib, "steamapps", "common", Unescape(m.Groups[1].Value));
            }
            return null;
        }

        public static string SteamPath()
        {
            string p = ReadRegistry(Registry.CurrentUser, @"Software\Valve\Steam", "SteamPath");
            if (p == null)
                p = ReadRegistry(Registry.LocalMachine, @"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath");
            if (p == null) return null;
            return p.Replace('/', '\\');
        }

        static string ReadRegistry(RegistryKey hive, string subKey, string name)
        {
            try
            {
                using (RegistryKey k = hive.OpenSubKey(subKey))
                {
                    if (k == null) return null;
                    string v = k.GetValue(name) as string;
                    return string.IsNullOrEmpty(v) ? null : v;
                }
            }
            catch (Exception)
            {
                return null;
            }
        }
    }
}
