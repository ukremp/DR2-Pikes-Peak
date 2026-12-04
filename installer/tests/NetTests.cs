using System;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Runtime.Versioning;
using System.Text;

namespace PikesPeak
{
    // GitHub only accepts TLS 1.2 and newer. An exe that does not say it targets .NET 4.7 or later gets the old
    // default (SSL 3 and TLS 1.0), so every HttpClient fails with "Could not create SSL/TLS secure channel".
    public static class NetTests
    {
        const string Target = ".NETFramework,Version=v4.8";

        public static void Net_AssemblyTargetsFramework48()
        {
            object[] a = typeof(Downloader).Assembly.GetCustomAttributes(typeof(TargetFrameworkAttribute), false);
            Assert.Equal(1, a.Length, "one TargetFramework attribute");
            Assert.Equal(Target, ((TargetFrameworkAttribute)a[0]).FrameworkName, "framework");
        }

        public static void Net_InstallerExeTargetsFramework48()
        {
            byte[] exe = File.ReadAllBytes(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "PikesPeakInstaller.exe"));
            Assert.True(Encoding.ASCII.GetString(exe).Contains(Target), "PikesPeakInstaller.exe carries " + Target);
        }

        // Windows picks the protocol (TLS 1.2 or 1.3) for every connection, the manifest check included,
        // and nothing narrows it afterwards.
        public static void Net_ProtocolIsSystemDefault()
        {
            new Downloader(new HttpClientHandler());
            Assert.Equal(SecurityProtocolType.SystemDefault, ServicePointManager.SecurityProtocol, "protocol");
        }
    }
}
