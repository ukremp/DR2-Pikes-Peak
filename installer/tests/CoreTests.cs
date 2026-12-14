using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Http;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace PikesPeak
{
    public class FakeHandler : HttpMessageHandler
    {
        public byte[] Body;
        public int Calls;

        public FakeHandler(string body) { Body = Encoding.UTF8.GetBytes(body); }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            Calls++;
            HttpResponseMessage r = new HttpResponseMessage(HttpStatusCode.OK);
            r.Content = new ByteArrayContent(Body);
            return Task.FromResult(r);
        }
    }

    public static class CoreTests
    {
        static string Fixture(string name)
        {
            string dir = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"..\tests\fixtures");
            return File.ReadAllText(Path.Combine(dir, name), Encoding.UTF8);
        }

        static string TempDir()
        {
            string d = Path.Combine(Path.GetTempPath(), "pikes_test_" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(d);
            return d;
        }

        static string Sha(string s)
        {
            using (System.Security.Cryptography.SHA256 h = System.Security.Cryptography.SHA256.Create())
            {
                return BitConverter.ToString(h.ComputeHash(Encoding.UTF8.GetBytes(s))).Replace("-", "");
            }
        }

        static string MakeZip(string dir, string entryName)
        {
            string z = Path.Combine(dir, Guid.NewGuid().ToString("N") + ".zip");
            using (ZipArchive a = ZipFile.Open(z, ZipArchiveMode.Create))
            {
                ZipArchiveEntry e = a.CreateEntry(entryName);
                using (StreamWriter w = new StreamWriter(e.Open())) w.Write("hello");
            }
            return z;
        }

        class SyncProgress : IProgress<long>
        {
            Action<long> a;
            public SyncProgress(Action<long> a) { this.a = a; }
            public void Report(long v) { a(v); }
        }

        // ---- Manifest ----

        public static void Manifest_ParsesFixture()
        {
            Manifest m = Manifest.Parse(Fixture("manifest.json"));
            Assert.Equal(1, m.Schema, "schema");
            Assert.Equal("1.2.3", m.App.Version, "app version");
            Assert.Equal("https://example.test/app.exe", m.App.Url, "app url");
            Assert.Equal("0.9.1", m.Mod.Version, "mod version");
            Assert.Equal("https://example.test/pikes-0.9.1.zip", m.Mod.PackageUrl, "package url");
            Assert.Equal(new string('B', 64), m.Mod.PackageSha256, "package sha");
            Assert.Equal(new string('C', 64), m.Mod.StageSha256, "stage sha");
            Assert.Equal(new string('D', 64), m.Mod.FrontendSha256, "frontend sha");
            Assert.Equal(new string('E', 64), m.Mod.GravelSha256, "gravel overlay sha");
            Assert.Equal(6000000000L, m.Mod.DiskBytes, "disk bytes");
            Assert.Equal(20, m.Mod.Minutes, "minutes");
            Assert.Equal(2, m.Python.Count, "python count");
            Assert.Equal("python", m.Python[0].Kind, "kind 0");
            Assert.Equal("wheel", m.Python[1].Kind, "kind 1");
            Assert.Equal("numpy-2.3.5-cp312-win_amd64.whl", m.Python[1].Name, "wheel name");
            Assert.Equal(690790, m.Dr2.AppId, "dr2 id");
            Assert.Equal(1, m.Dr2.ExeSha256.Count, "dr2 exe count");
            Assert.Equal(310560, m.Dr1.AppId, "dr1 id");
            Assert.Equal(2, m.PluginSha256.Count, "plugin count");
        }

        public static void Manifest_RejectsHttpUrl()
        {
            string json = Fixture("manifest.json").Replace("https://example.test/app.exe", "http://example.test/app.exe");
            Assert.Throws<ManifestException>(delegate { Manifest.Parse(json); });
        }

        public static void Manifest_RejectsShortSha()
        {
            string json = Fixture("manifest.json").Replace(new string('A', 64), new string('A', 63));
            Assert.Throws<ManifestException>(delegate { Manifest.Parse(json); });
        }

        // ---- Downloader ----

        public static void Download_RejectsHttp()
        {
            string dir = TempDir();
            FakeHandler h = new FakeHandler("abc");
            Downloader d = new Downloader(h);
            Assert.Throws<ArgumentException>(delegate
            {
                d.DownloadVerified(new Uri("http://example.test/x"), Sha("abc"), Path.Combine(dir, "x.bin"), null).Wait();
            });
            Assert.Equal(0, h.Calls, "no request was made");
        }

        public static void Download_HashMismatchDeletesFile()
        {
            string dir = TempDir();
            string dest = Path.Combine(dir, "x.bin");
            Downloader d = new Downloader(new FakeHandler("abc"));
            Assert.Throws<HashMismatchException>(delegate
            {
                d.DownloadVerified(new Uri("https://example.test/x"), new string('0', 64), dest, null).Wait();
            });
            Assert.True(!File.Exists(dest), "dest must not exist");
            Assert.True(!File.Exists(dest + ".part"), ".part must not exist");
        }

        public static void Download_GoodHashRenames()
        {
            string dir = TempDir();
            string dest = Path.Combine(dir, "x.bin");
            long reported = 0;
            Downloader d = new Downloader(new FakeHandler("abc"));
            d.DownloadVerified(new Uri("https://example.test/x"), Sha("abc").ToLowerInvariant(), dest,
                new SyncProgress(delegate(long n) { reported = n; })).Wait();
            Assert.True(File.Exists(dest), "dest exists");
            Assert.True(!File.Exists(dest + ".part"), ".part gone");
            Assert.Equal("abc", File.ReadAllText(dest), "content");
            Assert.Equal(3L, reported, "progress");
        }

        // ---- SafeZip ----

        public static void SafeZip_RejectsParentPath()
        {
            string dir = TempDir();
            string z = MakeZip(dir, "../evil.txt");
            string target = Path.Combine(dir, "out");
            Assert.Throws<UnsafeZipException>(delegate { SafeZip.ExtractInside(z, target); });
            Assert.True(!File.Exists(Path.Combine(dir, "evil.txt")), "nothing written outside");
        }

        public static void SafeZip_RejectsAbsolutePath()
        {
            string dir = TempDir();
            string z = MakeZip(dir, "/abs_evil.txt");
            string target = Path.Combine(dir, "out");
            Assert.Throws<UnsafeZipException>(delegate { SafeZip.ExtractInside(z, target); });
        }

        public static void SafeZip_ExtractsNormal()
        {
            string dir = TempDir();
            string z = MakeZip(dir, "sub/a.txt");
            string target = Path.Combine(dir, "out");
            SafeZip.ExtractInside(z, target);
            Assert.Equal("hello", File.ReadAllText(Path.Combine(target, @"sub\a.txt")), "content");
        }

        // ---- Steam ----

        public static void Steam_ParsesLibraryFolders()
        {
            List<string> libs = SteamLocator.LibraryFolders(Fixture("libraryfolders.vdf"));
            Assert.Equal(2, libs.Count, "count");
            Assert.Equal(@"D:\SteamLibrary", libs[0], "first");
            Assert.Equal(@"E:\Игры\Steam Library", libs[1], "second (Cyrillic)");
        }

        public static void Steam_FindsInstallDir()
        {
            string lib = TempDir();
            string apps = Path.Combine(lib, "steamapps");
            Directory.CreateDirectory(apps);
            File.WriteAllText(Path.Combine(apps, "appmanifest_690790.acf"), Fixture("appmanifest_690790.acf"), new UTF8Encoding(false));
            string found = SteamLocator.FindGame(690790, new string[] { Path.Combine(lib, "nothing_here"), lib });
            Assert.Equal(Path.Combine(lib, @"steamapps\common\DiRT Rally 2.0"), found, "install dir");
            Assert.True(SteamLocator.FindGame(310560, new string[] { lib }) == null, "absent game is null");
        }

        public static void Steam_PathDoesNotCrash()
        {
            string p = SteamLocator.SteamPath();
            Assert.True(p == null || p.Length > 0, "null or non-empty");
        }

        // ---- OwnedFiles / Sha256File ----

        public static void OwnedFiles_RoundTrip()
        {
            string dir = TempDir();
            string path = Path.Combine(dir, "sub", "installed.json");
            Assert.True(OwnedFiles.Load(path) == null, "absent is null");
            InstallRecord r = new InstallRecord();
            r.ModVersion = "0.9.1";
            r.Files = new List<OwnedFile>();
            r.Files.Add(new OwnedFile { Path = @"plugin\x.dll", Sha256 = new string('A', 64) });
            r.Files.Add(new OwnedFile { Path = @"Игры\y.txt", Sha256 = new string('B', 64) });
            OwnedFiles.Save(path, r);
            InstallRecord b = OwnedFiles.Load(path);
            Assert.Equal("0.9.1", b.ModVersion, "version");
            Assert.Equal(2, b.Files.Count, "count");
            Assert.Equal(@"Игры\y.txt", b.Files[1].Path, "unicode path");
            Assert.Equal(new string('A', 64), b.Files[0].Sha256, "sha");
        }

        public static void Sha256File_UpperCaseHex()
        {
            string dir = TempDir();
            string f = Path.Combine(dir, "a.txt");
            File.WriteAllText(f, "abc", new UTF8Encoding(false));
            Assert.Equal("BA7816BF8F01CFEA414140DE5DAE2223B00361A396177A9CB410FF61F20015AD", Sha256File.Of(f), "sha256(abc)");
        }
    }
}
