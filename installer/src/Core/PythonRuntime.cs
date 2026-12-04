using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace PikesPeak
{
    public class PythonRuntimeException : Exception
    {
        public PythonRuntimeException(string m) : base(m) { }
    }

    public class DevRuntimeArgs
    {
        public string Dir, ManifestPath;
    }

    public static class PythonRuntime
    {
        public const string PthName = "python312._pth";
        public const string PthText = "python312.zip\r\n.\r\n" + @"Lib\site-packages" + "\r\n";
        // Written last by a successful Assemble; lists the files it was assembled from.
        public const string ReadyName = "pikes-runtime.ok";

        static string ReadyText(IList<RuntimeFile> files)
        {
            List<string> lines = new List<string>();
            foreach (RuntimeFile f in files) lines.Add(f.Kind + " " + f.Name + " " + f.Sha256.ToUpperInvariant());
            lines.Sort(StringComparer.Ordinal);
            return string.Join("\n", lines.ToArray()) + "\n";
        }

        // True only when a successful Assemble of exactly these files wrote its marker (python.exe alone is not enough).
        public static bool IsReady(string runtimeDir, IList<RuntimeFile> files)
        {
            try
            {
                string marker = Path.Combine(runtimeDir, ReadyName);
                return File.Exists(marker) && File.Exists(Path.Combine(runtimeDir, "python.exe"))
                    && File.ReadAllText(marker, Encoding.UTF8) == ReadyText(files);
            }
            catch (IOException)
            {
                return false;
            }
        }

        // Returns the path of python.exe. Cached files whose SHA-256 matches are reused; others are downloaded.
        public static async Task<string> Assemble(IList<RuntimeFile> files, string cacheDir, string runtimeDir, Downloader d)
        {
            Directory.CreateDirectory(cacheDir);
            Directory.CreateDirectory(runtimeDir);
            string marker = Path.Combine(runtimeDir, ReadyName);
            if (File.Exists(marker)) File.Delete(marker);
            string site = Path.Combine(runtimeDir, @"Lib\site-packages");
            bool havePython = false;
            // Python first, so the wheels land after it whatever the list order.
            foreach (string kind in new string[] { "python", "wheel" })
            {
                foreach (RuntimeFile f in files)
                {
                    if (f.Kind != kind) continue;
                    CheckName(f.Name);
                    string local = Path.Combine(cacheDir, f.Name);
                    if (!(File.Exists(local) && string.Equals(Sha256File.Of(local), f.Sha256, StringComparison.OrdinalIgnoreCase)))
                        await d.DownloadVerified(new Uri(f.Url), f.Sha256, local, null).ConfigureAwait(false);
                    if (kind == "python")
                    {
                        SafeZip.ExtractInside(local, runtimeDir);
                        havePython = true;
                    }
                    else
                    {
                        SafeZip.ExtractInside(local, site);
                    }
                }
            }
            if (!havePython) throw new PythonRuntimeException("the file list has no Python embeddable package");
            string exe = Path.Combine(runtimeDir, "python.exe");
            if (!File.Exists(exe)) throw new PythonRuntimeException("the Python package has no python.exe");
            string pth = Path.Combine(runtimeDir, PthName);
            if (!File.Exists(pth)) throw new PythonRuntimeException("the Python package has no " + PthName);
            File.WriteAllText(pth, PthText, new UTF8Encoding(false));
            File.WriteAllText(marker, ReadyText(files), new UTF8Encoding(false));
            return exe;
        }

        static void CheckName(string name)
        {
            if (string.IsNullOrEmpty(name) || name.IndexOfAny(new char[] { '/', (char)92, ':' }) >= 0 || name == "." || name == "..")
                throw new ManifestException("runtime file name must be a plain file name: " + name);
        }

        // Accepts runtime.json (an array of {name,url,sha256,kind}) or a full manifest (its "python" list).
        public static List<RuntimeFile> ParseFiles(string json)
        {
            object root;
            try { root = new JavaScriptSerializer().DeserializeObject(json); }
            catch (Exception e) { throw new ManifestException("runtime list is not valid JSON: " + e.Message); }
            if (root is IDictionary) return Manifest.Parse(json).Python;
            IEnumerable arr = root as IEnumerable;
            if (arr == null || root is string) throw new ManifestException("runtime list must be an array");
            List<RuntimeFile> list = new List<RuntimeFile>();
            foreach (object o in arr)
            {
                IDictionary d = o as IDictionary;
                if (d == null) throw new ManifestException("runtime entries must be objects");
                RuntimeFile f = new RuntimeFile();
                f.Name = Field(d, "name");
                f.Url = Field(d, "url");
                f.Sha256 = Field(d, "sha256");
                f.Kind = Field(d, "kind");
                if (f.Kind != "python" && f.Kind != "wheel") throw new ManifestException("kind must be python or wheel: " + f.Kind);
                if (!f.Url.StartsWith("https://", StringComparison.OrdinalIgnoreCase)) throw new ManifestException("url must be https: " + f.Url);
                if (!System.Text.RegularExpressions.Regex.IsMatch(f.Sha256, "^[0-9A-Fa-f]{64}$")) throw new ManifestException("sha256 must be 64 hex digits: " + f.Name);
                CheckName(f.Name);
                list.Add(f);
            }
            return list;
        }

        static string Field(IDictionary d, string key)
        {
            string s = d.Contains(key) ? d[key] as string : null;
            if (string.IsNullOrEmpty(s)) throw new ManifestException("runtime entry: \"" + key + "\" must be a non-empty string");
            return s;
        }

        // null when args do not start the switch; throws ArgumentException when it is malformed.
        public static DevRuntimeArgs ParseDevArgs(string[] args)
        {
            int i = Array.IndexOf(args, "--dev-runtime");
            if (i < 0) return null;
            DevRuntimeArgs a = new DevRuntimeArgs();
            if (i + 1 >= args.Length) throw new ArgumentException("--dev-runtime needs a folder");
            a.Dir = args[i + 1];
            int m = Array.IndexOf(args, "--manifest");
            if (m >= 0)
            {
                if (m + 1 >= args.Length) throw new ArgumentException("--manifest needs a file");
                a.ManifestPath = args[m + 1];
            }
            return a;
        }
    }
}
