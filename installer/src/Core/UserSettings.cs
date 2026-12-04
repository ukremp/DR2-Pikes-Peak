using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;

namespace PikesPeak
{
    // <State>\settings.json: the game folders a friend picked with Change. Anything unreadable counts as "nothing
    // chosen"; saving never throws.
    public class UserSettings
    {
        public string Dr1, Dr2;

        public static string PathIn(string stateDir)
        {
            return Path.Combine(stateDir, "settings.json");
        }

        public static UserSettings Load(string stateDir)
        {
            UserSettings u = new UserSettings();
            try
            {
                string file = PathIn(stateDir);
                if (!File.Exists(file)) return u;
                IDictionary d = new JavaScriptSerializer().DeserializeObject(File.ReadAllText(file, Encoding.UTF8)) as IDictionary;
                if (d == null) return u;
                u.Dr1 = d.Contains("dr1") ? d["dr1"] as string : null;
                u.Dr2 = d.Contains("dr2") ? d["dr2"] as string : null;
            }
            catch (Exception) { return new UserSettings(); }
            return u;
        }

        // False when the file could not be written (the choice then holds for this run only).
        public bool Save(string stateDir)
        {
            try
            {
                Directory.CreateDirectory(stateDir);
                Dictionary<string, object> d = new Dictionary<string, object>();
                d["dr1"] = Dr1;
                d["dr2"] = Dr2;
                File.WriteAllText(PathIn(stateDir), new JavaScriptSerializer().Serialize(d), new UTF8Encoding(false));
                return true;
            }
            catch (Exception) { return false; }
        }
    }

    // app.log in the state folder (the support zip ships it). Never throws; one writer at a time.
    public static class AppLog
    {
        static readonly object Gate = new object();
        const long MaxBytes = 1000000;

        public static void Write(string stateDir, string text)
        {
            try
            {
                lock (Gate)
                {
                    Directory.CreateDirectory(stateDir);
                    string file = Path.Combine(stateDir, "app.log");
                    if (File.Exists(file) && new FileInfo(file).Length > MaxBytes) File.Delete(file);
                    File.AppendAllText(file, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " " + text + "\r\n", new UTF8Encoding(false));
                }
            }
            catch (Exception) { }
        }
    }
}
