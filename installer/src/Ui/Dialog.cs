using System;
using System.Windows;
using System.Windows.Controls;

namespace PikesPeak
{
    // Dark dialogs in the window's style, replacing MessageBox. Show returns the clicked button's index; Esc and
    // closing the dialog return cancelIndex.
    public static class Dialog
    {
        public static Window Build(string title, string text, string[] buttons, int defaultIndex, int cancelIndex,
            BannerKind kind)
        {
            Window d = XamlAssets.LoadWindow("Dialog.xaml");
            ((TextBlock)d.FindName("DialogTitle")).Text = title;
            ((TextBlock)d.FindName("DialogText")).Text = text;
            Border bar = (Border)d.FindName("KindBar");
            string brush = kind == BannerKind.Error ? "Red" : kind == BannerKind.Warning ? "Amber"
                : kind == BannerKind.Info ? "Blue" : "Accent";
            bar.SetResourceReference(Border.BackgroundProperty, brush);

            Panel panel = (Panel)d.FindName("Buttons");
            for (int i = 0; i < buttons.Length; i++)
            {
                Button b = new Button();
                b.Content = buttons[i];
                b.Margin = new Thickness(8, 0, 0, 0);
                b.SetResourceReference(FrameworkElement.StyleProperty, i == defaultIndex ? "MainButton" : "SecondaryButton");
                if (i == defaultIndex) { b.IsDefault = true; b.FontSize = 12; b.Padding = new Thickness(16, 7, 16, 7); }
                if (i == cancelIndex) b.IsCancel = true;
                int index = i;
                b.Click += delegate { d.Tag = index; d.Close(); };
                panel.Children.Add(b);
            }
            d.Tag = cancelIndex;
            return d;
        }

        public static int Show(Window owner, string title, string text, string[] buttons, int defaultIndex, int cancelIndex,
            BannerKind kind)
        {
            Window d = Build(title, text, buttons, defaultIndex, cancelIndex, kind);
            if (owner != null && owner.IsVisible) d.Owner = owner;
            else d.WindowStartupLocation = WindowStartupLocation.CenterScreen;
            d.ShowDialog();
            return d.Tag is int ? (int)d.Tag : cancelIndex;
        }
    }
}
