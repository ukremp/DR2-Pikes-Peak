using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;

namespace PikesPeak
{
    public class OwnedFile
    {
        public string Path, Sha256;
    }

    public class InstallRecord
    {
        public string ModVersion;
        public List<OwnedFile> Files = new List<OwnedFile>();
    }

    public static class OwnedFiles
    {
        public static InstallRecord Load(string path)
        {
            if (!File.Exists(path)) return null;
            IDictionary d = new JavaScriptSerializer().DeserializeObject(File.ReadAllText(path, Encoding.UTF8)) as IDictionary;
            if (d == null) return null;
            InstallRecord r = new InstallRecord();
            r.ModVersion = d["mod_version"] as string;
            IEnumerable files = d["files"] as IEnumerable;
            if (files != null)
            {
                foreach (object o in files)
                {
                    IDictionary f = o as IDictionary;
                    if (f == null) continue;
                    OwnedFile of = new OwnedFile();
                    of.Path = f["path"] as string;
                    of.Sha256 = f["sha256"] as string;
                    r.Files.Add(of);
                }
            }
            return r;
        }

        // Like Load, but never throws: null with reason == null when there is no record, null with a reason when the
        // record is malformed (not JSON, wrong shape, an entry without path or sha256).
        public static InstallRecord TryLoad(string path, out string reason)
        {
            reason = null;
            try
            {
                if (!File.Exists(path)) return null;
                object root = new JavaScriptSerializer().DeserializeObject(File.ReadAllText(path, Encoding.UTF8));
                IDictionary d = root as IDictionary;
                if (d == null) { reason = path + " is not a JSON object"; return null; }
                if (!(d["mod_version"] is string)) { reason = path + " has no mod_version"; return null; }
                object files = d["files"];
                if (files == null || files is string || files is IDictionary || !(files is IEnumerable))
                {
                    reason = path + " has no files list";
                    return null;
                }
                int i = 0;
                foreach (object o in (IEnumerable)files)
                {
                    IDictionary f = o as IDictionary;
                    if (f == null || string.IsNullOrEmpty(f["path"] as string) || string.IsNullOrEmpty(f["sha256"] as string))
                    {
                        reason = path + ": files entry " + i + " needs a path and a sha256";
                        return null;
                    }
                    i++;
                }
                return Load(path);
            }
            catch (Exception e)
            {
                reason = path + " could not be read: " + e.Message;
                return null;
            }
        }

        public static void Save(string path, InstallRecord r)
        {
            string dir = System.IO.Path.GetDirectoryName(System.IO.Path.GetFullPath(path));
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            List<object> files = new List<object>();
            foreach (OwnedFile f in r.Files)
            {
                Dictionary<string, object> e = new Dictionary<string, object>();
                e["path"] = f.Path;
                e["sha256"] = f.Sha256;
                files.Add(e);
            }
            Dictionary<string, object> top = new Dictionary<string, object>();
            top["mod_version"] = r.ModVersion;
            top["files"] = files;
            string tmp = path + ".tmp";
            File.WriteAllText(tmp, new JavaScriptSerializer().Serialize(top), new UTF8Encoding(false));
            if (File.Exists(path)) File.Delete(path);
            File.Move(tmp, path);
        }
    }
}
