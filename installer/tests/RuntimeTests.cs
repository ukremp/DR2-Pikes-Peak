using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Text;

namespace PikesPeak
{
    public static class RuntimeTests
    {
        static string TempDir()
        {
            string d = Path.Combine(Path.GetTempPath(), "pikes_rt_" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(d);
            return d;
        }

        static void MakeZip(string path, string[] names, string[] contents)
        {
            using (ZipArchive z = ZipFile.Open(path, ZipArchiveMode.Create))
            {
                for (int i = 0; i < names.Length; i++)
                {
                    ZipArchiveEntry e = z.CreateEntry(names[i]);
                    using (StreamWriter w = new StreamWriter(e.Open(), new UTF8Encoding(false)))
                        w.Write(contents[i]);
                }
            }
        }

        static RuntimeFile Entry(string cache, string name, string kind)
        {
            RuntimeFile f = new RuntimeFile();
            f.Name = name;
            f.Kind = kind;
            f.Url = "https://example.test/" + name;
            f.Sha256 = Sha256File.Of(Path.Combine(cache, name));
            return f;
        }

        // Builds a cache holding a fake embed zip and a fake wheel; returns the entries.
        static List<RuntimeFile> Fixtures(string cache, bool withPth)
        {
            Directory.CreateDirectory(cache);
            if (withPth)
                MakeZip(Path.Combine(cache, "python-3.12.0-embed-amd64.zip"),
                    new string[] { "python.exe", "python312._pth" },
                    new string[] { "MZ", "python312.zip\r\n.\r\n# import site\r\n" });
            else
                MakeZip(Path.Combine(cache, "python-3.12.0-embed-amd64.zip"),
                    new string[] { "python.exe" }, new string[] { "MZ" });
            MakeZip(Path.Combine(cache, "fakepkg-1.0-cp312-cp312-win_amd64.whl"),
                new string[] { "fakepkg/__init__.py", "fakepkg-1.0.dist-info/METADATA" },
                new string[] { "X = 1\n", "Name: fakepkg\n" });
            List<RuntimeFile> l = new List<RuntimeFile>();
            l.Add(Entry(cache, "python-3.12.0-embed-amd64.zip", "python"));
            l.Add(Entry(cache, "fakepkg-1.0-cp312-cp312-win_amd64.whl", "wheel"));
            return l;
        }

        public static void Runtime_LayoutAndPth()
        {
            string t = TempDir();
            string cache = Path.Combine(t, "cache");
            string rt = Path.Combine(t, "py");
            List<RuntimeFile> files = Fixtures(cache, true);
            FakeHandler h = new FakeHandler("never used");
            string exe = PythonRuntime.Assemble(files, cache, rt, new Downloader(h)).Result;
            Assert.Equal(Path.Combine(rt, "python.exe"), exe, "python.exe path");
            Assert.True(File.Exists(exe), "python.exe exists");
            Assert.True(File.Exists(Path.Combine(rt, @"Lib\site-packages\fakepkg\__init__.py")), "wheel extracted");
            string pth = File.ReadAllText(Path.Combine(rt, "python312._pth"), Encoding.ASCII);
            Assert.Equal(@"python312.zip" + "\r\n.\r\n" + @"Lib\site-packages" + "\r\n", pth, "_pth content");
            Assert.Equal(0, h.Calls, "cached files are not downloaded");
        }

        public static void Runtime_DownloadsMissingAndReplacesBadCache()
        {
            string t = TempDir();
            string cache = Path.Combine(t, "cache");
            List<RuntimeFile> files = Fixtures(cache, true);
            string wheel = Path.Combine(cache, files[1].Name);
            byte[] good = File.ReadAllBytes(wheel);
            File.WriteAllText(wheel, "corrupt");
            FakeHandler h = new FakeHandler("ignored");
            h.Body = good;
            PythonRuntime.Assemble(files, cache, Path.Combine(t, "py"), new Downloader(h)).Wait();
            Assert.Equal(1, h.Calls, "only the corrupt file is fetched again");
            Assert.True(File.Exists(Path.Combine(t, @"py\Lib\site-packages\fakepkg\__init__.py")), "wheel extracted");
        }

        public static void Runtime_MissingPthFails()
        {
            string t = TempDir();
            string cache = Path.Combine(t, "cache");
            List<RuntimeFile> files = Fixtures(cache, false);
            Assert.Throws<PythonRuntimeException>(delegate
            {
                PythonRuntime.Assemble(files, cache, Path.Combine(t, "py"), new Downloader(new FakeHandler("x"))).Wait();
            });
        }

        public static void Runtime_ParseFileListAndManifest()
        {
            string arr = "[{\"name\":\"a.zip\",\"url\":\"https://example.test/a.zip\",\"sha256\":\"" + new string('A', 64) + "\",\"kind\":\"python\"}]";
            List<RuntimeFile> l = PythonRuntime.ParseFiles(arr);
            Assert.Equal(1, l.Count, "array form");
            Assert.Equal("python", l[0].Kind, "kind");
            string full = File.ReadAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"..\tests\fixtures\manifest.json"), Encoding.UTF8);
            Assert.Equal(2, PythonRuntime.ParseFiles(full).Count, "full manifest form");
            Assert.Throws<ManifestException>(delegate { PythonRuntime.ParseFiles("[{\"name\":\"../x\",\"url\":\"https://e.test/x\",\"sha256\":\"" + new string('A', 64) + "\",\"kind\":\"wheel\"}]"); });
        }

        public static void Runtime_DevArgs()
        {
            Assert.True(PythonRuntime.ParseDevArgs(new string[0]) == null, "no switch");
            Assert.True(PythonRuntime.ParseDevArgs(new string[] { "--other" }) == null, "other switch");
            DevRuntimeArgs a = PythonRuntime.ParseDevArgs(new string[] { "--dev-runtime", "out", "--manifest", "m.json" });
            Assert.Equal("out", a.Dir, "dir");
            Assert.Equal("m.json", a.ManifestPath, "manifest");
            a = PythonRuntime.ParseDevArgs(new string[] { "--dev-runtime", "out" });
            Assert.True(a.ManifestPath == null, "manifest optional");
            Assert.Throws<ArgumentException>(delegate { PythonRuntime.ParseDevArgs(new string[] { "--dev-runtime" }); });
        }
    }
}
