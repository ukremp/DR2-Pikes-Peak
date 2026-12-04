using System;
using System.Diagnostics;
using System.Threading;

namespace PikesPeak
{
    // One copy of the app at a time (a second copy during a build would clean up the running build's work\next, or
    // roll back its swap). A named mutex, held by Main's thread for the life of the process. The elevated copy and
    // the copy a self-update starts overlap the copy that started them, which ends right after: they wait for it.
    public sealed class SingleInstance : IDisposable
    {
        public const string Name = @"Global\PikesPeakInstaller";
        public const string HandOverSwitch = "--handover";     // added by the self-update to the new copy's command line
        public const int HandOverWaitMs = 30000;
        public const string RunningMessage = "Pikes Peak Installer is already running. Use the window that is open "
            + "(it may be busy building), or wait until it has finished.";

        Mutex mutex;

        SingleInstance(Mutex m) { mutex = m; }

        // How long this copy waits for the guard: a hand-over (elevated relaunch or self-update) waits for the copy
        // that started it; any other start does not wait.
        public static int WaitMs(string[] args)
        {
            if (Array.IndexOf(args, "--elevated") >= 0 || Array.IndexOf(args, HandOverSwitch) >= 0) return HandOverWaitMs;
            return 0;
        }

        // The guard, or null when another copy holds it (still after waitMs). A guard left by a copy that was killed
        // (abandoned) is taken over. A guard created by an elevated copy cannot be opened by a normal one (access
        // denied): it exists, so another copy runs; a waiting copy tries again until waitMs is over.
        public static SingleInstance Acquire(string name, int waitMs)
        {
            Stopwatch sw = Stopwatch.StartNew();
            while (true)
            {
                Mutex m = null;
                try { m = new Mutex(false, name); }
                catch (UnauthorizedAccessException) { m = null; }
                if (m != null)
                {
                    int left = (int)Math.Max(0, waitMs - sw.ElapsedMilliseconds);
                    bool got;
                    try { got = m.WaitOne(left); }
                    catch (AbandonedMutexException) { got = true; }
                    if (got) return new SingleInstance(m);
                    m.Dispose();
                    return null;
                }
                if (sw.ElapsedMilliseconds >= waitMs) return null;
                Thread.Sleep(250);
            }
        }

        // Call on the thread that acquired it (Main's).
        public void Dispose()
        {
            if (mutex == null) return;
            try { mutex.ReleaseMutex(); }
            catch (ApplicationException) { }
            mutex.Dispose();
            mutex = null;
        }
    }
}
