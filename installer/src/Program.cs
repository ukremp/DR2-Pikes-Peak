using System;
using System.Collections.Generic;
using System.IO;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Text;

namespace PikesPeak
{
    public static class Program
    {
        [DllImport("kernel32.dll")]
        static extern bool AttachConsole(int pid);

        [STAThread]
        public static int Main(string[] args)
        {
            DevRuntimeArgs dev = null;
            try { dev = PythonRuntime.ParseDevArgs(args); }
            catch (ArgumentException e) { return Fail(e.Message); }
            if (dev != null) return RunDevRuntime(dev);
            bool elevated = Array.IndexOf(args, "--elevated") >= 0;
            // --install alone is the headless development install; with --elevated it is the window's own relaunch.
            bool headless = Array.IndexOf(args, "--install") >= 0 && !elevated;
            // One copy at a time; the guard is held (by this thread) until the window or the install has finished.
            using (SingleInstance guard = SingleInstance.Acquire(SingleInstance.Name, SingleInstance.WaitMs(args)))
            {
                if (guard == null)
                {
                    if (headless)
                    {
                        AttachConsole(-1);
                        Console.Error.WriteLine(SingleInstance.RunningMessage);
                    }
                    else Dialog.Show(null, AppInfo.Title, SingleInstance.RunningMessage, new[] { "OK" }, 0, 0, BannerKind.Info);
                    return 1;
                }
                if (headless) return RunInstall(args);
                return RunWindow(args);
            }
        }

        static int RunWindow(string[] args)
        {
            try { AppArgs.Parse(args); }
            catch (ArgumentException e)
            {
                Dialog.Show(null, AppInfo.Title, e.Message, new[] { "OK" }, 0, 0, BannerKind.Error);
                return 2;
            }
            System.Windows.Application app = new System.Windows.Application();
            app.ShutdownMode = System.Windows.ShutdownMode.OnMainWindowClose;
            app.DispatcherUnhandledException += delegate(object sender, System.Windows.Threading.DispatcherUnhandledExceptionEventArgs e)
            {
                AppLog.Write(Settings.DefaultStateDir(), "ERROR unhandled: " + e.Exception);
                e.Handled = true;
                try
                {
                    Dialog.Show(app.MainWindow, "Something went wrong", e.Exception.Message
                        + "\r\n\r\nThe details are in the app log; use Support zip and send it to the mod's author.",
                        new[] { "OK" }, 0, 0, BannerKind.Error);
                }
                catch (Exception) { }
            };
            AppDomain.CurrentDomain.UnhandledException += delegate(object sender, UnhandledExceptionEventArgs e)
            {
                AppLog.Write(Settings.DefaultStateDir(), "ERROR fatal: " + e.ExceptionObject);
            };
            MainWindow window = new MainWindow(args);
            app.Run(window.Window);
            return 0;
        }

        // Headless install (development until Task 13's window): --install --manifest FILE [--dev-target DIR]
        // [--dev-package ZIP] [--dev-python EXE]. An output hash mismatch cancels (never installs unverified here).
        static int RunInstall(string[] args)
        {
            AttachConsole(-1);
            try
            {
                Settings s = StartupSettings.Headless(args, Settings.FindGame);
                int mi = Array.IndexOf(args, "--manifest");
                if (mi < 0 || mi + 1 >= args.Length) return Fail("--install needs --manifest FILE");
                Manifest m = Manifest.Parse(File.ReadAllText(args[mi + 1], Encoding.UTF8));
                InstallOptions o = new InstallOptions();
                o.Report = delegate(string msg) { Console.WriteLine(msg); };
                o.OnEvent = delegate(BuildEvent ev)
                {
                    if (ev.Kind == BuildRunner.Progress) Console.WriteLine("[" + ev.Index + "/" + ev.Count + "] " + ev.Step + ": " + ev.Text);
                };
                o.ConfirmMismatch = delegate(string msg)
                {
                    Console.WriteLine(msg);
                    Console.WriteLine("cancelled: the headless install never installs unverified output");
                    return false;
                };
                return HeadlessInstall.Run(s, m, o, Elevation.CanWrite, Console.Out, Console.Error);
            }
            catch (ArgumentException e) { return Fail(e.Message); }
            catch (ManifestException e) { return Fail(e.Message); }
            catch (IOException e) { return Fail(e.Message); }
        }

        static int Fail(string msg)
        {
            AttachConsole(-1);
            Console.Error.WriteLine(msg);
            return 2;
        }

        static int RunDevRuntime(DevRuntimeArgs a)
        {
            AttachConsole(-1);
            try
            {
                string manifest = a.ManifestPath;
                if (manifest == null)
                    manifest = Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"..\..\release\runtime.json"));
                List<RuntimeFile> files = PythonRuntime.ParseFiles(File.ReadAllText(manifest, Encoding.UTF8));
                string dir = Path.GetFullPath(a.Dir);
                string cache = dir.TrimEnd((char)92, '/') + "_downloads";
                Downloader d = new Downloader(new HttpClientHandler());
                string exe = PythonRuntime.Assemble(files, cache, dir, d).Result;
                Console.WriteLine("python.exe: " + exe);
                return 0;
            }
            catch (Exception e)
            {
                Exception inner = e is AggregateException ? ((AggregateException)e).Flatten().InnerException : e;
                Console.Error.WriteLine("runtime assembly failed: " + inner.Message);
                return 1;
            }
        }
    }
}
