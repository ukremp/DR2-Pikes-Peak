using System;
using System.IO;

namespace PikesPeak
{
    // Resolves the settings the window starts with: found games, then the user's saved choices (settings.json in the
    // state folder), then anything passed explicitly on the command line, which always wins (an elevated copy is
    // given exactly the folders and state folder of the copy that started it).
    public static class StartupSettings
    {
        public static Settings Resolve(string[] rawArgs, Func<int, string> findGame, Func<string, UserSettings> loadUser, out UserSettings user)
        {
            AppArgs args = AppArgs.Parse(rawArgs);
            Settings s = Settings.FromArgs(rawArgs, findGame);
            if (args.State != null) s.StateDir = args.State;   // before the user settings are read from it
            user = loadUser(s.State);
            if (!string.IsNullOrEmpty(user.Dr2) && Directory.Exists(user.Dr2))
            {
                s.Dr2 = user.Dr2;
                if (args.DevTarget == null) s.Target = user.Dr2;
            }
            if (!string.IsNullOrEmpty(user.Dr1) && Directory.Exists(user.Dr1)) s.Dr1 = user.Dr1;
            args.ApplyTo(s);   // explicit switches win over everything above
            return s;
        }

        // The headless --install's settings: found games, then the explicit switches (--dr1, --dr2, --target, --state,
        // --dev-*). No saved user settings. A passed --dr2 is also the target unless --target or --dev-target is given.
        public static Settings Headless(string[] rawArgs, Func<int, string> findGame)
        {
            AppArgs args = AppArgs.Parse(rawArgs);
            Settings s = Settings.FromArgs(rawArgs, findGame);
            if (args.Dr2 != null && args.Target == null && args.DevTarget == null) s.Target = args.Dr2;
            args.ApplyTo(s);
            return s;
        }
    }
}
