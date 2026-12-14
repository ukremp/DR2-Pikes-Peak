using System;
using System.Collections.Generic;

namespace PikesPeak
{
    // Percent and time left from build_all.py's "PROGRESS i n step part" lines. Each part's share is where it starts
    // in the reference build (owner's PC, 2026-12-15, with the gravel step: 585 s in all; the "== step part (s)"
    // lines of logs\build.log). Parts it does not know fall back to (i-1)/n.
    public class ProgressEstimate
    {
        const double ReferenceSeconds = 585;
        static readonly Dictionary<string, double> PartStart = new Dictionary<string, double>
        {
            { "extract inputs", 0 },
            { "base convert", 15 }, { "base pack", 27 }, { "base location", 40 },
            { "stage resets", 106 }, { "stage trees", 248 }, { "stage objects", 328 },
            { "frontend assets", 462 }, { "frontend catalogue", 469 }, { "frontend gravel", 469 },
            { "frontend archive", 548 }, { "menus build", 557 }, { "check hashes", 558 },
        };
        static readonly Dictionary<string, string> PartName = new Dictionary<string, string>
        {
            { "extract inputs", "Reading your game files" },
            { "base convert", "Converting DR1's stage" }, { "base pack", "Packing the stage" },
            { "base location", "Making the Pikes Peak location" },
            { "stage resets", "Grass, crowds and reset walls" }, { "stage trees", "Trees and forest" },
            { "stage objects", "Roadside objects and buildings" },
            { "frontend assets", "Menu pictures" }, { "frontend catalogue", "Menu pictures" },
            { "frontend gravel", "Gravel surface" }, { "frontend archive", "Menu pictures" },
            { "menus build", "Menus" }, { "check hashes", "Checking the result" },
        };
        static readonly Dictionary<string, string> StepName = new Dictionary<string, string>
        {
            { "extract", "Reading your game files" }, { "base", "Building the base stage" },
            { "stage", "Building the stage" }, { "frontend", "Menu pictures" },
            { "menus", "Menus" }, { "check", "Checking the result" },
        };

        readonly Func<DateTime> clock;
        DateTime? started;

        public double Percent;
        public string Title;
        public string Detail;
        public string TimeLeft;
        public bool Finished;          // the build reported "ok"; what follows (the swap) is shown through Report

        public ProgressEstimate(Func<DateTime> clock)
        {
            this.clock = clock ?? (Func<DateTime>)delegate { return DateTime.UtcNow; };
        }

        public static string FriendlyStep(string step)
        {
            string f;
            return step != null && StepName.TryGetValue(step, out f) ? f : step;
        }

        // A Report line from the install (downloads before the build, the swap and its "close the game" wait after it)
        // is the card's title then; during the build the step name stays.
        public void Report(string msg)
        {
            if (Detail == null || Finished) Title = msg;
        }

        public void Update(BuildEvent ev)
        {
            if (ev != null && ev.Kind == "ok")
            {
                Finished = true;
                Percent = 100;
                Detail = "done";
                TimeLeft = null;
                return;
            }
            if (ev == null || ev.Kind != "progress" || ev.Count <= 0) return;
            DateTime now = clock();
            if (started == null) started = now;

            string key = ev.Step + " " + ev.Text;
            double start;
            string name;
            if (PartStart.TryGetValue(key, out start)) Percent = 100.0 * start / ReferenceSeconds;
            else Percent = 100.0 * Math.Max(0, ev.Index - 1) / ev.Count;
            Title = PartName.TryGetValue(key, out name) ? name : FriendlyStep(ev.Step);
            Detail = "step " + ev.Index + " of " + ev.Count + " · " + (int)Math.Round(Percent) + "%";

            double done = Percent / 100.0;
            double elapsed = (now - started.Value).TotalSeconds;
            if (done <= 0 || elapsed <= 0) { TimeLeft = null; return; }
            double remaining = elapsed * (1 - done) / done;
            TimeLeft = remaining < 60 ? "Less than a minute left"
                : "About " + (int)Math.Ceiling(remaining / 60.0) + " minutes left";
        }
    }
}
