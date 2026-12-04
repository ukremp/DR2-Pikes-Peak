using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Text;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Animation;
using WinForms = System.Windows.Forms;

namespace PikesPeak
{
    // The WPF window (layout B of spec 2026-12-04-installer-window-design.md). It runs the Core flows and shows what
    // ViewState decides; it decides nothing about what to offer itself. Every handler goes through Guard: an exception
    // is logged to app.log and shown in a dialog, never rethrown.
    public class MainWindow
    {
        class Outcome<T>
        {
            public T Value;
            public Exception Error;
        }

        public readonly Window Window;

        readonly string[] rawArgs;
        readonly AppArgs args;
        Settings s;
        UserSettings user;
        Manifest manifest;
        string manifestError;
        StartupInput input;
        StartupPlan plan;
        bool menusStale;
        bool busy, startupDone, closeConfirmed, actionRun, userCancelled, checking;
        string exePath;

        // What the window currently shows
        string operation;
        ProgressEstimate estimate;
        string progressTitle, progressDetail, timeLeft;
        double progressPercent;
        string problemTitle;
        List<string> problems;
        Screen screen = Screen.Home, logReturn = Screen.Home;
        readonly StringBuilder logText = new StringBuilder();

        // Named elements (XamlAssets.MainWindowNames)
        TextBlock versionText, headerTitle, headerSubtitle, bannerTitle, bannerText, mainNote, progressTitleText,
            progressDetailText, timeLeftText, gamesLine, dr2Path, dr1Path, versionLine, buildLine;
        Button minimizeButton, closeButton, bannerButton, mainButton, detailsLink, repairButton, detailsButton,
            uninstallLink, checkAgainButton, supportZipButton, showLogLink, dr2Change, dr1Change, openLogButton,
            openFolderButton, backButton, copyLogButton, logBackButton, aboutBackButton, aboutGitHubLink,
            footerWhatIs, footerSupportZip, footerGitHub;
        Border banner, progressCard, gamesCard;
        Grid headerArt;
        FrameworkElement homePanel, detailsPanel, logPanel, aboutPanel;
        ProgressBar progressBar;
        TextBox logBox;
        ViewState current;

        public MainWindow(string[] cmdArgs)
        {
            rawArgs = cmdArgs;
            try { args = AppArgs.Parse(cmdArgs); }
            catch (ArgumentException) { args = new AppArgs(); }
            Window = XamlAssets.LoadWindow("MainWindow.xaml");
            Window.Title = AppInfo.Title + " " + AppInfo.Version;
            Window.Height = ViewState.WindowHeight(SystemParameters.WorkArea.Height);
            try { Window.Icon = XamlAssets.AppIcon(); }
            catch (Exception) { }   // the exe's own icon still shows
            checking = true;
            Find();
            Wire();
            versionText.Text = AppInfo.Version;
            Window.ContentRendered += OnShownAsync;
            Window.Closing += OnClosing;
            Refresh();
        }

        // ---- elements and events ----

        T N<T>(string name) where T : class
        {
            T t = Window.FindName(name) as T;
            if (t == null) throw new InvalidOperationException("the window has no " + name);
            return t;
        }

        void Find()
        {
            versionText = N<TextBlock>("VersionText");
            headerTitle = N<TextBlock>("HeaderTitle");
            headerSubtitle = N<TextBlock>("HeaderSubtitle");
            bannerTitle = N<TextBlock>("BannerTitle");
            bannerText = N<TextBlock>("BannerText");
            mainNote = N<TextBlock>("MainNote");
            progressTitleText = N<TextBlock>("ProgressTitle");
            progressDetailText = N<TextBlock>("ProgressDetail");
            timeLeftText = N<TextBlock>("TimeLeft");
            gamesLine = N<TextBlock>("GamesLine");
            dr2Path = N<TextBlock>("Dr2Path");
            dr1Path = N<TextBlock>("Dr1Path");
            versionLine = N<TextBlock>("VersionLine");
            buildLine = N<TextBlock>("BuildLine");
            minimizeButton = N<Button>("MinimizeButton");
            closeButton = N<Button>("CloseButton");
            bannerButton = N<Button>("BannerButton");
            mainButton = N<Button>("MainButton");
            detailsLink = N<Button>("DetailsLink");
            repairButton = N<Button>("RepairButton");
            detailsButton = N<Button>("DetailsButton");
            uninstallLink = N<Button>("UninstallLink");
            checkAgainButton = N<Button>("CheckAgainButton");
            supportZipButton = N<Button>("SupportZipButton");
            showLogLink = N<Button>("ShowLogLink");
            dr2Change = N<Button>("Dr2Change");
            dr1Change = N<Button>("Dr1Change");
            openLogButton = N<Button>("OpenLogButton");
            openFolderButton = N<Button>("OpenFolderButton");
            backButton = N<Button>("BackButton");
            copyLogButton = N<Button>("CopyLogButton");
            logBackButton = N<Button>("LogBackButton");
            aboutBackButton = N<Button>("AboutBackButton");
            aboutGitHubLink = N<Button>("AboutGitHubLink");
            footerWhatIs = N<Button>("FooterWhatIs");
            footerSupportZip = N<Button>("FooterSupportZip");
            footerGitHub = N<Button>("FooterGitHub");
            banner = N<Border>("Banner");
            progressCard = N<Border>("ProgressCard");
            gamesCard = N<Border>("GamesCard");
            headerArt = N<Grid>("HeaderArt");
            homePanel = N<FrameworkElement>("HomePanel");
            detailsPanel = N<FrameworkElement>("DetailsPanel");
            logPanel = N<FrameworkElement>("LogPanel");
            aboutPanel = N<FrameworkElement>("AboutPanel");
            progressBar = N<ProgressBar>("ProgressBar");
            logBox = N<TextBox>("LogText");
        }

        void Wire()
        {
            minimizeButton.Click += delegate { Window.WindowState = WindowState.Minimized; };
            closeButton.Click += delegate { Window.Close(); };
            mainButton.Click += delegate { Guard(OnMain); };
            bannerButton.Click += delegate { Guard(OnBanner); };
            repairButton.Click += delegate { Guard(delegate { return DoRepair(false); }); };
            uninstallLink.Click += delegate { Guard(DoUninstall); };
            checkAgainButton.Click += delegate { Guard(CheckAgain); };
            supportZipButton.Click += delegate { Guard(DoSupportZip); };
            footerSupportZip.Click += delegate { Guard(DoSupportZip); };
            detailsLink.Click += delegate { Show(Screen.Details); };
            detailsButton.Click += delegate { Show(Screen.Details); };
            showLogLink.Click += delegate { ShowLog(); };
            openLogButton.Click += delegate { ShowLog(); };
            backButton.Click += delegate { Show(Screen.Home); };
            logBackButton.Click += delegate { Show(logReturn); };
            aboutBackButton.Click += delegate { Show(Screen.Home); };
            footerWhatIs.Click += delegate { Show(Screen.About); };
            footerGitHub.Click += delegate { OpenRepository(); };
            aboutGitHubLink.Click += delegate { OpenRepository(); };
            dr2Change.Click += delegate { Guard(delegate { return ChooseFolder(true); }); };
            dr1Change.Click += delegate { Guard(delegate { return ChooseFolder(false); }); };
            openFolderButton.Click += delegate { OpenInstallFolder(); };
            copyLogButton.Click += delegate
            {
                try { Clipboard.SetText(logText.ToString()); }
                catch (Exception e) { Log("could not copy the log: " + e.Message, true); }
            };
        }

        void Show(Screen sc)
        {
            screen = sc;
            Refresh();
        }

        void ShowLog()
        {
            if (screen != Screen.Log) logReturn = screen;
            screen = Screen.Log;
            Refresh();
            logBox.ScrollToEnd();
        }

        // ---- what to show ----

        void Refresh()
        {
            ViewInput v = new ViewInput();
            v.Input = input ?? new StartupInput();
            v.Plan = plan ?? StartupPlan.Build(v.Input);
            v.Operation = operation;
            v.ProgressTitle = progressTitle;
            v.ProgressDetail = progressDetail;
            v.ProgressPercent = progressPercent;
            v.TimeLeft = timeLeft;
            v.ProblemTitle = problemTitle;
            v.Problems = problems;
            v.Screen = screen;
            v.Dr2Path = s != null ? s.Dr2 : null;
            v.Dr1Path = s != null ? s.Dr1 : null;
            v.InstalledSize = InstalledSize();
            v.Verified = ViewState.IsVerified(input != null ? input.Record : null, manifest);
            v.Checking = checking;
            // Cancel stops the build's python; before it starts (downloads) and after it ends (the swap) there is
            // nothing it could stop, and an uninstall or app download is never stopped half-way.
            v.CancelAllowed = (operation == "install" || operation == "update" || operation == "repair")
                && estimate != null && estimate.Detail != null && !estimate.Finished && !userCancelled;
            Apply(ViewState.From(v));
        }

        void Apply(ViewState vs)
        {
            current = vs;
            headerTitle.Text = vs.HeaderTitle;
            headerSubtitle.Text = vs.HeaderSubtitle;
            headerSubtitle.SetResourceReference(TextBlock.ForegroundProperty, vs.SubtitleGreen ? "Green" : "TextDim");
            headerArt.Height = vs.CompactHeader || screen != Screen.Home ? 64 : 180;

            homePanel.Visibility = screen == Screen.Home ? Visibility.Visible : Visibility.Collapsed;
            detailsPanel.Visibility = screen == Screen.Details ? Visibility.Visible : Visibility.Collapsed;
            logPanel.Visibility = screen == Screen.Log ? Visibility.Visible : Visibility.Collapsed;
            aboutPanel.Visibility = screen == Screen.About ? Visibility.Visible : Visibility.Collapsed;

            // Banner
            banner.Visibility = vs.Banner == BannerKind.None ? Visibility.Collapsed : Visibility.Visible;
            if (vs.Banner != BannerKind.None)
            {
                string fill = vs.Banner == BannerKind.Error ? "ErrorFill" : vs.Banner == BannerKind.Warning ? "WarningFill" : "InfoFill";
                string edge = vs.Banner == BannerKind.Error ? "Red" : vs.Banner == BannerKind.Warning ? "Amber" : "Blue";
                banner.SetResourceReference(Border.BackgroundProperty, fill);
                banner.SetResourceReference(Border.BorderBrushProperty, edge);
                bannerTitle.Text = vs.BannerTitle ?? "";
                bannerText.Text = vs.BannerText ?? "";
                bannerText.Visibility = string.IsNullOrEmpty(vs.BannerText) ? Visibility.Collapsed : Visibility.Visible;
                bannerButton.Visibility = string.IsNullOrEmpty(vs.BannerButton) ? Visibility.Collapsed : Visibility.Visible;
                bannerButton.Content = vs.BannerButton ?? "";
                bannerButton.IsEnabled = !busy;
            }

            // Main action
            mainButton.Content = vs.MainLabel;
            mainButton.IsEnabled = vs.MainEnabled && (startupDone || vs.Main == MainAction.Cancel);
            mainNote.Text = vs.MainNote ?? "";
            mainNote.Visibility = string.IsNullOrEmpty(vs.MainNote) ? Visibility.Collapsed : Visibility.Visible;

            // Progress
            progressCard.Visibility = vs.ShowProgress ? Visibility.Visible : Visibility.Collapsed;
            progressTitleText.Text = vs.ProgressTitle ?? "Starting…";
            progressDetailText.Text = vs.ProgressDetail ?? "";
            timeLeftText.Text = vs.TimeLeft ?? " ";
            SetProgress(vs.ProgressPercent);

            gamesCard.Visibility = vs.ShowProgress ? Visibility.Collapsed : Visibility.Visible;
            gamesLine.Text = vs.GamesLine;
            detailsLink.Visibility = vs.ShowDetailsLink ? Visibility.Visible : Visibility.Collapsed;

            Visible(repairButton, vs.ShowRepair);
            Visible(detailsButton, vs.ShowRepair && vs.ShowDetailsLink);
            Visible(uninstallLink, vs.ShowUninstall);
            Visible(checkAgainButton, vs.ShowCheckAgain);
            Visible(supportZipButton, vs.ShowSupportZipButton);
            Visible(showLogLink, vs.ShowLogLink);
            repairButton.IsEnabled = uninstallLink.IsEnabled = checkAgainButton.IsEnabled = !busy && startupDone;

            // Details
            dr2Path.Text = vs.Dr2Short ?? "(not found)";
            dr2Path.ToolTip = vs.Dr2Full;
            dr1Path.Text = vs.Dr1Short ?? "(not found)";
            dr1Path.ToolTip = vs.Dr1Full;
            dr2Change.IsEnabled = dr1Change.IsEnabled = !busy && startupDone;
            versionLine.Text = vs.VersionLine ?? "Not installed";
            buildLine.Text = vs.BuildLine ?? " ";
            buildLine.SetResourceReference(TextBlock.ForegroundProperty, vs.BuildLineWarning ? "Amber" : "Green");
            openFolderButton.IsEnabled = s != null && s.HasTarget && Directory.Exists(s.Poc);

            footerSupportZip.IsEnabled = !busy && startupDone;
        }

        static void Visible(UIElement e, bool show)
        {
            e.Visibility = show ? Visibility.Visible : Visibility.Collapsed;
        }

        // The bar eases to its new value unless Windows' animations are turned off.
        void SetProgress(double percent)
        {
            double to = Math.Max(0, Math.Min(100, percent));
            if (SystemParameters.ClientAreaAnimation && progressCard.IsVisible)
            {
                DoubleAnimation a = new DoubleAnimation(to, new Duration(TimeSpan.FromMilliseconds(300)));
                a.EasingFunction = new CubicEase();
                progressBar.BeginAnimation(RangeBase.ValueProperty, a);
            }
            else
            {
                progressBar.BeginAnimation(RangeBase.ValueProperty, null);
                progressBar.Value = to;
            }
        }

        string InstalledSize()
        {
            if (input == null || input.Record == null) return null;
            long total = 0;
            foreach (OwnedFile f in input.Record.Files)
            {
                try { if (File.Exists(f.Path)) total += new FileInfo(f.Path).Length; }
                catch (Exception) { }
            }
            return total <= 0 ? null : (total / 1e9).ToString("0.0") + " GB";
        }

        // ---- logging and threads ----

        string StateDir
        {
            get { return s != null ? s.State : Settings.DefaultStateDir(); }
        }

        void Log(string text, bool error)
        {
            AppLog.Write(StateDir, (error ? "ERROR " : "") + text);
            Post(delegate
            {
                string line = (error ? "! " : "") + text + Environment.NewLine;
                logText.Append(line);
                logBox.AppendText(line);
                if (screen == Screen.Log) logBox.ScrollToEnd();
            });
        }

        void Post(Action a)
        {
            if (Window.Dispatcher.CheckAccess()) { a(); return; }
            try { Window.Dispatcher.BeginInvoke(a); }
            catch (InvalidOperationException) { }
        }

        async void Guard(Func<Task> body)
        {
            try { await body(); }
            catch (Exception e) { Crash(e); }
        }

        void Crash(Exception e)
        {
            Exception inner = Unwrap(e);
            Log("unexpected error: " + inner, true);
            EndOperation();
            Tell("Something went wrong", inner.Message + "\r\n\r\nThe details are in the log. Use Support zip and send it to the mod's author.",
                BannerKind.Error);
        }

        static Exception Unwrap(Exception e)
        {
            while (e is AggregateException && e.InnerException != null) e = ((AggregateException)e).Flatten().InnerException;
            return e;
        }

        void Tell(string title, string text, BannerKind kind)
        {
            try { Dialog.Show(Window, title, text, new[] { "OK" }, 0, 0, kind); }
            catch (Exception) { }
        }

        bool Ask(string title, string text, string yes, string no, bool yesIsDefault, BannerKind kind)
        {
            return Dialog.Show(Window, title, text, new[] { yes, no }, yesIsDefault ? 0 : 1, 1, kind) == 0;
        }

        // ---- operations ----

        void BeginOperation(string op, string title)
        {
            busy = true;
            userCancelled = false;
            operation = op;
            estimate = new ProgressEstimate(null);
            progressTitle = title;
            progressDetail = null;
            progressPercent = 0;
            timeLeft = null;
            problems = null;
            problemTitle = null;
            screen = Screen.Home;
            Refresh();
        }

        void EndOperation()
        {
            busy = false;
            operation = null;
            estimate = null;
            Refresh();
        }

        void OnProgress(BuildEvent ev)
        {
            Post(delegate
            {
                if (estimate == null) return;
                // A Cancel pressed while nothing could be stopped yet takes effect as soon as the build runs.
                if (userCancelled) StopBuild();
                estimate.Update(ev);
                progressTitle = estimate.Title;
                progressDetail = estimate.Detail;
                progressPercent = estimate.Percent;
                timeLeft = estimate.TimeLeft;
                if (ev.Kind == BuildRunner.Progress)
                    Log("Step " + ev.Index + " of " + ev.Count + ": " + ev.Step + (string.IsNullOrEmpty(ev.Text) ? "" : " - " + ev.Text), false);
                Refresh();
            });
        }

        InstallOptions Options()
        {
            InstallOptions o = new InstallOptions();
            o.Report = delegate(string msg)
            {
                Post(delegate
                {
                    if (estimate != null)
                    {
                        estimate.Report(msg);   // before the build's steps, and after it (the swap's waits)
                        progressTitle = estimate.Title;
                    }
                    Refresh();
                });
                Log(msg, false);
            };
            o.OnEvent = OnProgress;
            o.ConfirmMismatch = ConfirmMismatch;
            return o;
        }

        // Called on the worker thread: asks on the UI thread and waits for the answer. Cancel is the default.
        bool ConfirmMismatch(string text)
        {
            if (userCancelled) return false;
            try
            {
                return (bool)Window.Dispatcher.Invoke((Func<bool>)delegate
                {
                    return Dialog.Show(Window, "The build differs from the release", text,
                        new[] { "Install anyway (unverified)", "Cancel" }, 1, 1, BannerKind.Error) == 0;
                });
            }
            catch (Exception) { return false; }
        }

        async Task<Outcome<T>> Work<T>(string op, string title, Func<T> f)
        {
            BeginOperation(op, title);
            Log(title, false);
            Outcome<T> o = new Outcome<T>();
            try { o.Value = await Task.Run(f); }
            catch (Exception e) { o.Error = Unwrap(e); }
            EndOperation();
            return o;
        }

        // ---- start-up ----

        async void OnShownAsync(object sender, EventArgs e)
        {
            Window.ContentRendered -= OnShownAsync;
            try
            {
                await StartUp();
            }
            catch (Exception ex) { Crash(ex); }
            startupDone = true;
            Refresh();
            if (args.Elevated && args.Action != null && !actionRun && plan != null)
            {
                actionRun = true;
                Guard(delegate { return RunAction(args.Action); });
            }
        }

        async Task StartUp()
        {
            exePath = Process.GetCurrentProcess().MainModule.FileName;
            SelfUpdater.CleanupOld(exePath);
            try
            {
                s = StartupSettings.Resolve(rawArgs, Settings.FindGame, UserSettings.Load, out user);
            }
            catch (ArgumentException ex)
            {
                s = new Settings();
                user = new UserSettings();
                Log(ex.Message, true);
            }
            Log(AppInfo.Title + " " + AppInfo.Version, false);
            Log("DiRT Rally 2.0: " + (s.Dr2 ?? "(not found)"), false);
            Log("DiRT Rally: " + (s.Dr1 ?? "(not found)"), false);
            Log("target: " + (s.HasTarget ? s.TargetDir : "(none)") + "; state folder: " + s.State + (args.Elevated ? " (elevated copy)" : ""), false);
            if (s.HasTarget && s.Target != s.Dr2) Log("target folder (--dev-target): " + s.Target, false);

            Settings st = s;
            try
            {
                List<string> notes = await Task.Run(delegate
                {
                    return st.HasTarget ? StagedInstall.OnStart(st) : new List<string>();
                });
                foreach (string n in notes) Log(n, false);
            }
            catch (Exception ex) { Log("start-up clean-up failed: " + Unwrap(ex).Message, true); }

            await Check(true);

            if (plan.AppUpdateAvailable && plan.UpdateAvailable && args.ManifestPath == null && !args.Elevated)
            {
                // Both updates are out: the banner shows the mod update, so the app update is offered here.
                if (Ask("A new installer is available", "Version " + manifest.App.Version + " of this app is available. Download it, check it and restart now?",
                    "Update now", "Not now", true, BannerKind.Info))
                    await ApplyAppUpdate();
            }
            if (plan.RepairOffer != null && !args.Elevated && !busy)
            {
                if (Ask("The menus need a repair", plan.RepairOffer, "Repair now", "Not now", true, BannerKind.Warning))
                    await DoRepair(true);
            }
        }

        // Loads the manifest, re-reads the install record, checks the menus, and rebuilds the plan.
        async Task Check(bool atStart)
        {
            checking = true;
            Refresh();
            manifest = null;
            manifestError = null;
            try
            {
                manifest = await Task.Run(delegate { return LoadManifest(); });
            }
            catch (Exception ex) { manifestError = Unwrap(ex).Message; }
            if (manifest == null) Log("manifest: " + manifestError, true);
            else Log("manifest loaded: mod " + manifest.Mod.Version + ", app " + (manifest.App != null ? manifest.App.Version : "?"), false);

            StartupInput inp = NewInput();
            StartupPlan first = StartupPlan.Build(inp);
            if (first.Installed && manifest != null && RuntimeAvailable())
            {
                Settings sc = s;
                Manifest mc = manifest;
                try
                {
                    inp.MenusStale = await Task.Run(delegate { return Maintenance.MenusStale(sc, mc, null); });
                }
                catch (Exception ex) { inp.MenusError = Unwrap(ex).Message; }
            }
            input = inp;
            plan = StartupPlan.Build(inp);
            menusStale = inp.MenusStale == true;
            checking = false;
            if (plan.Notice != null) Log(plan.Notice, true);
            foreach (string w in plan.Warnings) Log(w, true);
            Log(plan.Status, false);
            Refresh();
        }

        StartupInput NewInput()
        {
            StartupInput inp = new StartupInput();
            inp.Manifest = manifest;
            inp.ManifestError = manifestError;
            inp.HasDr1 = !string.IsNullOrEmpty(s.Dr1);
            inp.HasDr2 = !string.IsNullOrEmpty(s.Dr2);
            inp.AppVersion = AppInfo.Version;
            inp.Poc = s.HasTarget ? s.Poc : null;
            inp.Record = s.HasTarget ? StagedInstall.LoadRecord(s, delegate(string m) { Log(m, false); }) : null;
            return inp;
        }

        bool RuntimeAvailable()
        {
            return !string.IsNullOrEmpty(s.DevPython) || File.Exists(Path.Combine(s.State, @"python\python.exe"));
        }

        // A local --manifest file, else the release manifest from GitHub (HTTPS only).
        Manifest LoadManifest()
        {
            string text;
            try
            {
                if (args.ManifestPath != null) text = File.ReadAllText(args.ManifestPath, Encoding.UTF8);
                else
                {
                    if (!AppInfo.ManifestUrl.StartsWith("https://")) throw new InvalidOperationException("the manifest address is not https");
                    using (HttpClient c = new HttpClient())
                    {
                        c.Timeout = TimeSpan.FromSeconds(20);
                        text = c.GetStringAsync(AppInfo.ManifestUrl).Result;
                    }
                }
            }
            catch (Exception e)
            {
                Exception inner = Unwrap(e);
                throw new InvalidOperationException(args.ManifestPath != null
                    ? "could not read the manifest file " + args.ManifestPath + ": " + inner.Message
                    : inner.Message);
            }
            try { return Manifest.Parse(text); }
            catch (ManifestException e) { throw new InvalidOperationException("the manifest could not be read: " + e.Message); }
        }

        async Task CheckAgain()
        {
            if (busy) return;
            problems = null;
            problemTitle = null;
            await Check(false);
        }

        async Task ApplyAppUpdate()
        {
            Manifest m = manifest;
            string dest = Path.Combine(s.State, "downloads", "PikesPeakInstaller.new.exe");
            string url = m.App.Url, sha = m.App.Sha256;
            Outcome<int> o = await Work("download", "Downloading the new installer…", delegate
            {
                Downloader d = new Downloader(new HttpClientHandler());
                d.DownloadVerified(new Uri(url), sha, dest, null).Wait();
                return 0;
            });
            if (o.Error != null)
            {
                Log("app update failed: " + o.Error.Message, true);
                Tell("The update was not installed", "The new version could not be downloaded or did not match its checksum, so nothing was changed.\r\n\r\n"
                    + o.Error.Message, BannerKind.Warning);
                return;
            }
            try
            {
                closeConfirmed = true;
                SelfUpdater.Apply(exePath, dest);
            }
            catch (Exception ex)
            {
                closeConfirmed = false;
                Log("app update could not be applied: " + Unwrap(ex).Message, true);
                Tell("The update was not installed", "The new version could not replace this one: " + Unwrap(ex).Message, BannerKind.Warning);
            }
        }

        // ---- game folders ----

        void SetDr2(string dir)
        {
            s.Dr2 = dir;
            if (args.DevTarget == null && args.Target == null) s.Target = dir;
        }

        class Owner : WinForms.IWin32Window
        {
            public IntPtr Handle { get; set; }
        }

        async Task ChooseFolder(bool dr2)
        {
            if (busy) return;
            using (WinForms.FolderBrowserDialog d = new WinForms.FolderBrowserDialog())
            {
                d.Description = dr2 ? "Pick the DiRT Rally 2.0 folder (it holds dirtrally2.exe)." : "Pick the DiRT Rally folder (it holds drt.exe).";
                string cur = dr2 ? s.Dr2 : s.Dr1;
                if (!string.IsNullOrEmpty(cur) && Directory.Exists(cur)) d.SelectedPath = cur;
                Owner owner = new Owner();
                owner.Handle = new WindowInteropHelper(Window).Handle;
                if (d.ShowDialog(owner) != WinForms.DialogResult.OK) return;
                string exe = Path.Combine(d.SelectedPath, dr2 ? "dirtrally2.exe" : "drt.exe");
                if (!File.Exists(exe) && !Ask("That folder looks wrong", "There is no " + Path.GetFileName(exe) + " in that folder. Use it anyway?",
                        "Use it anyway", "Cancel", false, BannerKind.Warning))
                    return;
                if (dr2) { SetDr2(d.SelectedPath); user.Dr2 = d.SelectedPath; }
                else { s.Dr1 = d.SelectedPath; user.Dr1 = d.SelectedPath; }
                if (!user.Save(s.State)) Log("could not save the folder choice; it holds for this run only", true);
                Log((dr2 ? "DiRT Rally 2.0: " : "DiRT Rally: ") + d.SelectedPath, false);
            }
            await Reload();
        }

        // Re-reads the install record and rebuilds the plan after a change (the manifest and the menu verdict stay).
        async Task Reload()
        {
            StartupInput inp = NewInput();
            inp.MenusStale = menusStale ? (bool?)true : null;
            input = inp;
            plan = StartupPlan.Build(inp);
            foreach (string w in plan.Warnings) Log(w, true);
            Refresh();
            await Task.FromResult(0);
        }

        // ---- actions ----

        Task OnMain()
        {
            if (current == null) return Task.FromResult(0);
            switch (current.Main)
            {
                case MainAction.Install:
                case MainAction.Update: return DoInstall();
                case MainAction.Play: return DoPlay();
                case MainAction.Cancel: CancelOperation(); break;
            }
            return Task.FromResult(0);
        }

        Task OnBanner()
        {
            if (current == null || busy) return Task.FromResult(0);
            if (current.BannerAction == MainAction.Update) return DoInstall();
            if (plan != null && plan.AppUpdateAvailable) return ApplyAppUpdate();
            return Task.FromResult(0);
        }

        void CancelOperation()
        {
            if (!busy || current == null || !current.MainEnabled) return;
            if (!Ask("Stop the build?", "Stopping now leaves your game as it was before; the next start cleans up what was not finished.",
                    "Stop the build", "Keep building", false, BannerKind.Warning))
                return;
            userCancelled = true;
            Log("stopped by the user", false);
            StopBuild();
            Refresh();
        }

        // Install/Update/Repair/Uninstall change files in the game folder. ActionGate first refuses a target this app
        // must not touch (never probing it); then, when this process cannot write there, it starts an elevated copy of
        // the app that runs that one action, and closes this one. True = do not run the action here.
        async Task<bool> StopBeforeAction(string action)
        {
            Settings st = s;
            Manifest m = manifest;
            bool elevated = args.Elevated;
            ActionGateResult g;
            try
            {
                g = await Task.Run(delegate
                {
                    // An elevated copy was started because the target was not writable: it does not probe again.
                    Func<string, bool> canWrite = elevated ? (Func<string, bool>)delegate(string d) { return true; } : Elevation.CanWrite;
                    return ActionGate.Check(action, st, m, new GameProcessProbe(), canWrite);
                });
            }
            catch (Exception ex)
            {
                Log(action + " check failed: " + Unwrap(ex).Message, true);
                return true;
            }
            if (g.Refused)
            {
                problemTitle = "The " + action + " cannot start yet";
                problems = new List<string>();
                foreach (Problem p in g.Problems)
                {
                    Log(p.Message, true);
                    problems.Add(p.Message);
                }
                Refresh();
                return true;
            }
            if (!g.NeedsElevation) return false;
            if (!Ask("Administrator permission needed", "Windows needs your permission to change files in " + s.TargetDir
                    + ". The app will restart with administrator rights to do this.", "Continue", "Cancel", true, BannerKind.Info))
                return true;
            Log("restarting elevated for " + action, false);
            if (Elevation.RelaunchElevated(AppArgs.RelaunchLine(rawArgs, action, s.Dr1, s.Dr2, s.Target, s.State)))
            {
                closeConfirmed = true;
                Window.Close();
            }
            else Log("administrator permission was not given; nothing was changed", true);
            return true;
        }

        Task RunAction(string action)
        {
            switch (action)
            {
                case "install":
                case "update": return DoInstall();
                case "repair": return DoRepair(false);
                case "uninstall": return DoUninstall();
            }
            return Task.FromResult(0);
        }

        async Task DoInstall()
        {
            if (busy || manifest == null) return;
            string action = plan.Installed ? "update" : "install";
            if (!args.Elevated && !Ask(plan.Installed ? "Update Pikes Peak?" : "Install Pikes Peak?", Precheck.ConfirmText(manifest, plan.Installed),
                    plan.Installed ? "Update" : "Install", "Cancel", true, BannerKind.None))
                return;
            if (await StopBeforeAction(action)) return;
            Settings st = s;
            Manifest m = manifest;
            InstallOptions o = Options();
            Outcome<InstallResult> r = await Work(action, "Getting ready…", delegate { return StagedInstall.Install(st, m, o); });
            await Finish(action, r);
        }

        async Task DoRepair(bool alreadyAsked)
        {
            if (busy || manifest == null) return;
            if (!alreadyAsked && !args.Elevated)
            {
                string text = "Repair rebuilds the game's menu files and replaces everything in " + Path.Combine(s.Poc, "menu")
                    + " (including any change you made there by hand). The rest of the install is not touched. It takes a few seconds.";
                if (!Ask("Repair the menus?", text, "Repair", "Cancel", true, BannerKind.None)) return;
            }
            if (await StopBeforeAction("repair")) return;
            Settings st = s;
            Manifest m = manifest;
            InstallOptions o = Options();
            Outcome<InstallResult> r = await Work("repair", "Repairing the menus…", delegate { return Maintenance.Repair(st, m, o); });
            await Finish("repair", r);
        }

        // Decides on Ok, never on ExitCode: a refused or cancelled install has ExitCode 0 and Ok false.
        async Task Finish(string action, Outcome<InstallResult> o)
        {
            FinishOutcome how = ViewState.Outcome(userCancelled, o.Error, o.Value);
            userCancelled = false;
            if (how == FinishOutcome.Stopped)
            {
                await Reload();
                Tell("Stopped", "The " + action + " was stopped. Your game is as it was before.", BannerKind.Info);
                return;
            }
            if (how == FinishOutcome.Failed)
            {
                Log(action + " failed: " + o.Error, true);
                await Reload();
                Tell("The " + action + " failed", o.Error.Message
                    + "\r\n\r\nNothing was left half-done that the next start cannot clean up. Use Support zip and send it to the mod's author.",
                    BannerKind.Error);
                return;
            }
            InstallResult r = o.Value;
            if (how == FinishOutcome.Done)
            {
                menusStale = false;
                Log(r.Message ?? "Done.", false);
                await Reload();
                Tell("Done", r.Message ?? "Done.", BannerKind.None);
                return;
            }
            if (how == FinishOutcome.Problems)
            {
                problemTitle = "The " + action + " cannot start yet";
                problems = new List<string>();
                foreach (Problem p in r.Problems)
                {
                    Log(p.Message, true);
                    problems.Add(p.Message);
                }
                await Reload();
                return;
            }
            string msg = r.Message ?? "The " + action + " did not finish.";
            Log(msg, !r.Cancelled);
            await Reload();
            Tell(r.Cancelled ? "Cancelled" : "The " + action + " did not finish", msg, r.Cancelled ? BannerKind.Info : BannerKind.Error);
        }

        async Task DoPlay()
        {
            Log("starting DiRT Rally 2.0 through Steam", false);
            Maintenance.Play();
            await Task.FromResult(0);
        }

        async Task DoUninstall()
        {
            if (busy) return;
            InstallRecord rec = StagedInstall.LoadRecord(s, delegate(string m) { Log(m, false); });
            if (!args.Elevated)
            {
                string text = "Uninstall removes the files this app installed in " + s.Poc + " (with the plugin's own log and settings, "
                    + "plugin.log and pikes_plugin.ini) and the plugin " + Settings.DllName + " from the game folder, and this app's Python "
                    + "files and downloads. Nothing else is touched; other files you changed or added there are kept and listed.";
                if (!Ask("Uninstall Pikes Peak?", text, "Uninstall", "Keep it", false, BannerKind.Warning)) return;
            }
            if (await StopBeforeAction("uninstall")) return;
            Settings st = s;
            Manifest m2 = manifest;
            Outcome<List<string>> o = await Work("uninstall", "Removing Pikes Peak…", delegate { return Maintenance.Uninstall(st, rec, m2); });
            if (o.Error != null)
            {
                Log("uninstall failed: " + o.Error, true);
                await Reload();
                Tell("The uninstall failed", o.Error.Message, BannerKind.Error);
                return;
            }
            foreach (string k in o.Value) Log("kept: " + k, false);
            string summary = Maintenance.UninstallMessage(st, o.Value);
            Log(summary.Split('\r')[0], false);
            await Reload();
            Tell("Uninstalled", summary, BannerKind.None);
        }

        async Task DoSupportZip()
        {
            if (s == null) return;
            string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            string poc = s.HasTarget ? s.Poc : s.State;
            string zip = SupportZip.Create(desktop, s.State, poc);
            Log("support zip: " + zip, false);
            Tell("Support zip made", "It is on your Desktop:\r\n" + zip
                + "\r\n\r\nIt holds the app's logs, the last build result and the install record. The logs show folder paths, which may include your Windows user name. Send it to the mod's author.",
                BannerKind.None);
            await Task.FromResult(0);
        }

        // https://raw.githubusercontent.com/<owner>/<repo>/main/manifest.json -> https://github.com/<owner>/<repo>
        static string RepositoryUrl()
        {
            Uri u = new Uri(AppInfo.ManifestUrl);
            string[] parts = u.AbsolutePath.Trim('/').Split('/');
            return parts.Length >= 2 ? "https://github.com/" + parts[0] + "/" + parts[1] : "https://github.com/";
        }

        void OpenRepository()
        {
            try { Process.Start(RepositoryUrl()); }
            catch (Exception e) { Log("could not open the repository page: " + e.Message, true); }
        }

        void OpenInstallFolder()
        {
            try
            {
                if (s != null && s.HasTarget && Directory.Exists(s.Poc)) Process.Start("explorer.exe", "\"" + s.Poc + "\"");
            }
            catch (Exception e) { Log("could not open the folder: " + e.Message, true); }
        }

        // ---- closing ----

        void OnClosing(object sender, System.ComponentModel.CancelEventArgs e)
        {
            if (!busy || closeConfirmed) return;
            int answer = Dialog.Show(Window, "Close while it is building?", "Closing now stops it. Whatever was not finished is undone or cleaned up the next time the app starts, "
                + "but the install will not be complete.", new[] { "Stop and close", "Keep building" }, 1, 1, BannerKind.Warning);
            if (answer != 0) { e.Cancel = true; return; }
            closeConfirmed = true;
            Log("closed during an operation", true);
            StopBuild();
        }

        // The build runs in python.exe, a child process that would outlive this window: stop the app's own runtime.
        void StopBuild()
        {
            if (s == null || !string.IsNullOrEmpty(s.DevPython)) return;
            string py = Path.Combine(s.State, @"python\python.exe");
            foreach (Process p in Process.GetProcessesByName("python"))
            {
                try
                {
                    if (string.Equals(p.MainModule.FileName, py, StringComparison.OrdinalIgnoreCase)) p.Kill();
                }
                catch (Exception) { }
                finally { p.Dispose(); }
            }
        }
    }
}
