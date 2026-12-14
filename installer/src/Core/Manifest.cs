using System;
using System.Collections;
using System.Collections.Generic;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

namespace PikesPeak
{
    public class ManifestException : Exception
    {
        public ManifestException(string m) : base(m) { }
    }

    public class AppEntry
    {
        public string Version, Url, Sha256;
    }

    public class ModEntry
    {
        public string Version, PackageUrl, PackageSha256, StageSha256, FrontendSha256, GravelSha256;
        public long DiskBytes;
        public int Minutes;
    }

    public class RuntimeFile
    {
        public string Name, Url, Sha256, Kind;
    }

    public class GameEntry
    {
        public int AppId;
        public List<string> ExeSha256 = new List<string>();
    }

    public class Manifest
    {
        public int Schema;
        public AppEntry App;
        public ModEntry Mod;
        public List<RuntimeFile> Python = new List<RuntimeFile>();
        public GameEntry Dr2;
        public GameEntry Dr1;
        public List<string> PluginSha256 = new List<string>();

        static readonly Regex Hex64 = new Regex("^[0-9A-Fa-f]{64}$");

        public static Manifest Parse(string json)
        {
            object root;
            try
            {
                root = new JavaScriptSerializer().DeserializeObject(json);
            }
            catch (Exception e)
            {
                throw new ManifestException("manifest is not valid JSON: " + e.Message);
            }
            IDictionary top = root as IDictionary;
            if (top == null) throw new ManifestException("manifest root must be an object");

            Manifest m = new Manifest();
            m.Schema = (int)Num(top, "schema", "manifest");
            if (m.Schema != 1) throw new ManifestException("unsupported manifest schema " + m.Schema);

            IDictionary app = Obj(top, "app");
            m.App = new AppEntry();
            m.App.Version = Str(app, "version", "app");
            m.App.Url = Url(app, "url", "app");
            m.App.Sha256 = Sha(app, "sha256", "app");

            IDictionary mod = Obj(top, "mod");
            m.Mod = new ModEntry();
            m.Mod.Version = Str(mod, "version", "mod");
            m.Mod.PackageUrl = Url(mod, "package_url", "mod");
            m.Mod.PackageSha256 = Sha(mod, "package_sha256", "mod");
            m.Mod.StageSha256 = Sha(mod, "stage_sha256", "mod");
            m.Mod.FrontendSha256 = Sha(mod, "frontend_sha256", "mod");
            m.Mod.GravelSha256 = Sha(mod, "gravel_sha256", "mod");         // the gravel road-look overlay (1.2.0)
            m.Mod.DiskBytes = Num(mod, "disk_bytes", "mod");
            m.Mod.Minutes = (int)Num(mod, "minutes", "mod");

            foreach (object o in Arr(top, "python"))
            {
                IDictionary d = o as IDictionary;
                if (d == null) throw new ManifestException("python entries must be objects");
                RuntimeFile f = new RuntimeFile();
                f.Name = Str(d, "name", "python");
                f.Url = Url(d, "url", "python");
                f.Sha256 = Sha(d, "sha256", "python");
                f.Kind = Str(d, "kind", "python");
                if (f.Kind != "python" && f.Kind != "wheel")
                    throw new ManifestException("python entry kind must be python or wheel: " + f.Kind);
                m.Python.Add(f);
            }

            m.Dr2 = new GameEntry();
            IDictionary dr2 = Obj(top, "dr2");
            m.Dr2.AppId = (int)Num(dr2, "app_id", "dr2");
            foreach (object o in Arr(dr2, "exe_sha256")) m.Dr2.ExeSha256.Add(CheckSha(o, "dr2.exe_sha256"));

            m.Dr1 = new GameEntry();
            m.Dr1.AppId = (int)Num(Obj(top, "dr1"), "app_id", "dr1");

            foreach (object o in Arr(top, "plugin_sha256")) m.PluginSha256.Add(CheckSha(o, "plugin_sha256"));
            return m;
        }

        static object Get(IDictionary d, string key, string where)
        {
            if (!d.Contains(key) || d[key] == null) throw new ManifestException(where + ": missing \"" + key + "\"");
            return d[key];
        }

        static IDictionary Obj(IDictionary d, string key)
        {
            IDictionary o = Get(d, key, "manifest") as IDictionary;
            if (o == null) throw new ManifestException("\"" + key + "\" must be an object");
            return o;
        }

        static IEnumerable Arr(IDictionary d, string key)
        {
            object o = Get(d, key, "manifest");
            if (o is string || !(o is IEnumerable) || o is IDictionary)
                throw new ManifestException("\"" + key + "\" must be an array");
            return (IEnumerable)o;
        }

        static string Str(IDictionary d, string key, string where)
        {
            string s = Get(d, key, where) as string;
            if (s == null || s.Length == 0) throw new ManifestException(where + ": \"" + key + "\" must be a non-empty string");
            return s;
        }

        static long Num(IDictionary d, string key, string where)
        {
            object o = Get(d, key, where);
            if (o is string || o is bool || !(o is IConvertible))
                throw new ManifestException(where + ": \"" + key + "\" must be a number");
            return Convert.ToInt64(o);
        }

        static string Url(IDictionary d, string key, string where)
        {
            string s = Str(d, key, where);
            Uri u;
            if (!Uri.TryCreate(s, UriKind.Absolute, out u) || u.Scheme != Uri.UriSchemeHttps)
                throw new ManifestException(where + ": \"" + key + "\" must be an https:// URL: " + s);
            return s;
        }

        static string Sha(IDictionary d, string key, string where)
        {
            return CheckSha(Get(d, key, where), where + "." + key);
        }

        static string CheckSha(object o, string where)
        {
            string s = o as string;
            if (s == null || !Hex64.IsMatch(s)) throw new ManifestException(where + ": must be 64 hex digits");
            return s;
        }
    }
}
