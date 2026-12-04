using System;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Security.Cryptography;
using System.Threading.Tasks;

namespace PikesPeak
{
    public class HashMismatchException : Exception
    {
        public HashMismatchException(string m) : base(m) { }
    }

    public class Downloader
    {
        readonly HttpClient client;

        static Downloader()
        {
            // TLS 1.3 may be missing on older systems; TLS 1.2 alone is enough.
            try
            {
                ServicePointManager.SecurityProtocol = (SecurityProtocolType)12288 | SecurityProtocolType.Tls12;
            }
            catch (NotSupportedException)
            {
                ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
            }
        }

        public Downloader(HttpMessageHandler handler)
        {
            client = new HttpClient(handler);
            client.Timeout = TimeSpan.FromMinutes(30);
        }

        public async Task DownloadVerified(Uri url, string sha256, string dest, IProgress<long> progress)
        {
            if (url == null || url.Scheme != Uri.UriSchemeHttps)
                throw new ArgumentException("only https:// downloads are allowed: " + url, "url");
            string dir = Path.GetDirectoryName(Path.GetFullPath(dest));
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            string part = dest + ".part";
            string actual;
            try
            {
                using (HttpResponseMessage resp = await client.GetAsync(url, HttpCompletionOption.ResponseHeadersRead).ConfigureAwait(false))
                {
                    resp.EnsureSuccessStatusCode();
                    using (Stream src = await resp.Content.ReadAsStreamAsync().ConfigureAwait(false))
                    using (FileStream fs = new FileStream(part, FileMode.Create, FileAccess.Write, FileShare.None))
                    using (SHA256 h = SHA256.Create())
                    {
                        byte[] buf = new byte[81920];
                        long total = 0;
                        int n;
                        while ((n = await src.ReadAsync(buf, 0, buf.Length).ConfigureAwait(false)) > 0)
                        {
                            fs.Write(buf, 0, n);
                            h.TransformBlock(buf, 0, n, null, 0);
                            total += n;
                            if (progress != null) progress.Report(total);
                        }
                        h.TransformFinalBlock(buf, 0, 0);
                        actual = Sha256File.Hex(h.Hash);
                    }
                }
            }
            catch
            {
                TryDelete(part);
                throw;
            }
            if (!string.Equals(actual, sha256, StringComparison.OrdinalIgnoreCase))
            {
                TryDelete(part);
                TryDelete(dest);
                throw new HashMismatchException("SHA-256 mismatch for " + url + ": expected " + sha256 + " but got " + actual);
            }
            if (File.Exists(dest)) File.Delete(dest);
            File.Move(part, dest);
        }

        static void TryDelete(string p)
        {
            try { if (File.Exists(p)) File.Delete(p); } catch (IOException) { } catch (UnauthorizedAccessException) { }
        }
    }
}
