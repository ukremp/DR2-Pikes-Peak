using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;

namespace PikesPeak
{
    // The embedded XAML loads, has every named element the window code uses, and follows the design's rules.
    public static class XamlTests
    {
        internal static void Sta(Action a)
        {
            Exception err = null;
            Thread t = new Thread(delegate () { try { a(); } catch (Exception e) { err = e; } });
            t.SetApartmentState(ApartmentState.STA);
            t.Start();
            t.Join();
            if (err != null) throw new AssertException(err.GetType().Name + ": " + err.Message);
        }

        static IEnumerable<DependencyObject> All(DependencyObject root)
        {
            yield return root;
            foreach (object c in LogicalTreeHelper.GetChildren(root))
            {
                DependencyObject d = c as DependencyObject;
                if (d == null) continue;
                foreach (DependencyObject x in All(d)) yield return x;
            }
        }

        static string Text(string name)
        {
            using (Stream s = typeof(XamlAssets).Assembly.GetManifestResourceStream(name))
            using (StreamReader r = new StreamReader(s))
                return r.ReadToEnd();
        }

        public static void Xaml_ThemeLoads()
        {
            Sta(delegate
            {
                ResourceDictionary d = XamlAssets.Load("Theme.xaml") as ResourceDictionary;
                Assert.True(d != null, "theme is a ResourceDictionary");
                string[,] want = {
                    { "Bg", "#FF14171C" }, { "Panel", "#FF1C2027" }, { "Hover", "#FF252A33" }, { "Stroke", "#FF2C323C" },
                    { "Text", "#FFE9ECF2" }, { "TextDim", "#FF939CAB" }, { "Accent", "#FFF28C28" }, { "OnAccent", "#FF16110B" },
                    { "Green", "#FF5FC98B" }, { "Blue", "#FF4FA3E3" }, { "Amber", "#FFE9A94A" }, { "Red", "#FFE06C75" } };
                for (int i = 0; i < want.GetLength(0); i++)
                {
                    SolidColorBrush b = d[want[i, 0]] as SolidColorBrush;
                    Assert.True(b != null, "brush " + want[i, 0]);
                    Assert.Equal(want[i, 1], b.Color.ToString(), "colour of " + want[i, 0]);
                }
            });
        }

        public static void Xaml_WindowHasEveryName()
        {
            Sta(delegate
            {
                Window w = XamlAssets.LoadWindow("MainWindow.xaml");
                Assert.Equal(520.0, w.Width, "width");
                Assert.Equal(620.0, w.Height, "height");
                foreach (string n in XamlAssets.MainWindowNames)
                    Assert.True(w.FindName(n) != null, "named element " + n);
            });
        }

        public static void Xaml_TextUsesWrapOrTrim()
        {
            Sta(delegate
            {
                Window w = XamlAssets.LoadWindow("MainWindow.xaml");
                foreach (DependencyObject d in All(w))
                {
                    TextBlock t = d as TextBlock;
                    if (t == null) continue;
                    Assert.True(t.TextWrapping == TextWrapping.Wrap || t.TextTrimming != TextTrimming.None,
                        "TextBlock '" + (t.Name ?? "") + "' (" + t.Text + ") wraps or trims");
                }
            });
        }

        public static void Xaml_ButtonsHaveNamesAndFocus()
        {
            Sta(delegate
            {
                Window w = XamlAssets.LoadWindow("MainWindow.xaml");
                int count = 0;
                foreach (DependencyObject d in All(w))
                {
                    Button b = d as Button;
                    if (b == null) continue;
                    count++;
                    string label = AutomationProperties.GetName(b);
                    if (string.IsNullOrEmpty(label)) label = b.Content as string;
                    Assert.True(!string.IsNullOrEmpty(label), "button " + b.Name + " has a name");
                    Assert.True(b.FocusVisualStyle != null || (b.Style != null && HasFocusStyle(b.Style)),
                        "button " + b.Name + " has a visible focus style");
                }
                Assert.True(count >= 15, "found the buttons: " + count);
            });
        }

        static bool HasFocusStyle(Style s)
        {
            for (Style x = s; x != null; x = x.BasedOn)
                foreach (SetterBase sb in x.Setters)
                {
                    Setter st = sb as Setter;
                    if (st != null && st.Property == FrameworkElement.FocusVisualStyleProperty && st.Value != null) return true;
                }
            return false;
        }

        static List<Button> DialogButtons(Window d)
        {
            Panel p = (Panel)d.FindName("Buttons");
            List<Button> list = new List<Button>();
            foreach (object c in p.Children) list.Add((Button)c);
            return list;
        }

        public static void Dialog_Builds()
        {
            Sta(delegate
            {
                Window d = Dialog.Build("Uninstall Pikes Peak?", "This removes everything the app added.",
                    new[] { "Uninstall", "Keep it" }, 1, 1, BannerKind.Warning);
                List<Button> b = DialogButtons(d);
                Assert.Equal(2, b.Count, "two buttons");
                Assert.Equal("Uninstall", b[0].Content, "first");
                Assert.Equal("Keep it", b[1].Content, "second");
                Assert.True(b[1].IsDefault && !b[0].IsDefault, "default is the second");
                Assert.Equal("Uninstall Pikes Peak?", ((TextBlock)d.FindName("DialogTitle")).Text, "title");
                Assert.Equal("This removes everything the app added.", ((TextBlock)d.FindName("DialogText")).Text, "text");
            });
        }

        public static void Dialog_EscCancels()
        {
            Sta(delegate
            {
                Window d = Dialog.Build("Close?", "A build is running.", new[] { "Stop and close", "No" }, 1, 1, BannerKind.Warning);
                List<Button> b = DialogButtons(d);
                Assert.True(b[1].IsCancel && !b[0].IsCancel, "Esc maps to the cancel button");
            });
        }

        public static void Dialog_MismatchDefaultsToCancel()
        {
            Sta(delegate
            {
                Window d = Dialog.Build("The build differs", "…", new[] { "Install anyway (unverified)", "Cancel" }, 1, 1,
                    BannerKind.Error);
                List<Button> b = DialogButtons(d);
                Assert.True(b[1].IsDefault && b[1].IsCancel, "Cancel is default and Esc");
                Assert.True(!b[0].IsDefault, "Install anyway is not the default");
            });
        }

        // When the window is shorter than 620 (small screens at high scaling), the screens scroll inside it.
        public static void Xaml_ScreensScroll()
        {
            Sta(delegate
            {
                Window w = XamlAssets.LoadWindow("MainWindow.xaml");
                DependencyObject d = (DependencyObject)w.FindName("HomePanel");
                bool found = false;
                for (DependencyObject p = LogicalTreeHelper.GetParent(d); p != null; p = LogicalTreeHelper.GetParent(p))
                    if (p is ScrollViewer) { found = true; break; }
                Assert.True(found, "the screens sit in a ScrollViewer");
            });
        }

        // The app icon (the orange double peak of the title bar) is embedded with the usual Windows sizes.
        public static void Icon_HasStandardSizes()
        {
            Sta(delegate
            {
                using (Stream s = typeof(XamlAssets).Assembly.GetManifestResourceStream("app.ico"))
                {
                    Assert.True(s != null, "app.ico is embedded");
                    System.Windows.Media.Imaging.IconBitmapDecoder d = new System.Windows.Media.Imaging.IconBitmapDecoder(s,
                        System.Windows.Media.Imaging.BitmapCreateOptions.None, System.Windows.Media.Imaging.BitmapCacheOption.OnLoad);
                    List<int> sizes = new List<int>();
                    foreach (System.Windows.Media.Imaging.BitmapFrame f in d.Frames) sizes.Add(f.PixelWidth);
                    foreach (int want in new[] { 16, 24, 32, 48, 256 })
                        Assert.True(sizes.Contains(want), "icon has " + want + " px (has " + string.Join(",", sizes.ConvertAll(x => x.ToString()).ToArray()) + ")");
                }
                Assert.True(XamlAssets.AppIcon() != null, "XamlAssets.AppIcon loads it for the window");
            });
        }

        public static void Icon_BuiltIntoTheExe()
        {
            string build = File.ReadAllText(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"..\build.cmd"));
            Assert.True(build.Contains("/win32icon:app.ico"), "build.cmd gives the exe its icon");
        }

        public static void Xaml_NoBitmaps()
        {
            foreach (string name in new[] { "Theme.xaml", "MainWindow.xaml" })
            {
                string x = Text(name).ToLowerInvariant();
                foreach (string bad in new[] { ".png", ".jpg", ".jpeg", ".bmp", ".dds", "pack://" })
                    Assert.True(!x.Contains(bad), name + " has no " + bad);
            }
        }
    }
}
