using System;

namespace PikesPeak
{
    public static class ProgressEstimateTests
    {
        static BuildEvent P(int i, int n, string step, string text)
        {
            BuildEvent e = new BuildEvent();
            e.Kind = "progress";
            e.Index = i;
            e.Count = n;
            e.Step = step;
            e.Text = text;
            return e;
        }

        public static void Progress_StartsAtStepShare()
        {
            DateTime now = new DateTime(2026, 12, 4, 12, 0, 0);
            ProgressEstimate p = new ProgressEstimate(delegate { return now; });
            p.Update(P(1, 6, "extract", "inputs"));
            Assert.Equal(0.0, p.Percent, "starts at 0");
            Assert.Equal("step 1 of 6 · 0%", p.Detail, "detail");
            Assert.True(p.TimeLeft == null, "no estimate yet");
            Assert.Equal("Reading your game files", p.Title, "friendly title");
        }

        public static void Progress_LaterPartsUseTheirMeasuredShare()
        {
            DateTime now = new DateTime(2026, 12, 4, 12, 0, 0);
            ProgressEstimate p = new ProgressEstimate(delegate { return now; });
            p.Update(P(1, 6, "extract", "inputs"));
            p.Update(P(3, 6, "stage", "trees"));
            Assert.True(p.Percent > 40 && p.Percent < 60, "trees start near half way: " + p.Percent);
            Assert.True(p.Detail.StartsWith("step 3 of 6 · "), "detail: " + p.Detail);
            Assert.Equal("Trees and forest", p.Title, "title");
        }

        public static void Progress_TimeLeftAfterFirstStep()
        {
            DateTime now = new DateTime(2026, 12, 4, 12, 0, 0);
            ProgressEstimate p = new ProgressEstimate(delegate { return now; });
            p.Update(P(1, 6, "extract", "inputs"));
            now = now.AddSeconds(250);
            p.Update(P(3, 6, "stage", "trees"));
            // done share d = Percent/100 after 250 s: remaining = 250 * (1 - d) / d seconds
            double d = p.Percent / 100.0;
            int expected = (int)Math.Ceiling(250 * (1 - d) / d / 60.0);
            Assert.Equal("About " + expected + " minutes left", p.TimeLeft, "estimate");

            DateTime t2 = new DateTime(2026, 12, 4, 12, 0, 0);
            ProgressEstimate q = new ProgressEstimate(delegate { return t2; });
            q.Update(P(1, 6, "extract", "inputs"));
            t2 = t2.AddSeconds(490);
            q.Update(P(6, 6, "check", "hashes"));
            Assert.Equal("Less than a minute left", q.TimeLeft, "near the end");
        }

        public static void Progress_FriendlyNames()
        {
            string[] steps = { "extract", "base", "stage", "frontend", "menus", "check" };
            foreach (string s in steps)
            {
                string f = ProgressEstimate.FriendlyStep(s);
                Assert.True(!string.IsNullOrEmpty(f) && f != s, "friendly name for " + s + ": " + f);
            }
            Assert.Equal("unknown_step", ProgressEstimate.FriendlyStep("unknown_step"), "unknown ids pass through");
        }

        public static void Progress_IgnoresOtherEvents()
        {
            DateTime now = new DateTime(2026, 12, 4, 12, 0, 0);
            ProgressEstimate p = new ProgressEstimate(delegate { return now; });
            p.Update(P(3, 6, "stage", "trees"));
            double before = p.Percent;
            foreach (string kind in new[] { "fail", "menus" })
            {
                BuildEvent e = new BuildEvent();
                e.Kind = kind;
                e.Text = "x";
                p.Update(e);
            }
            Assert.Equal(before, p.Percent, "unchanged");
        }

        // Report lines (downloads, the swap's "close the game" wait) show before the steps and after the build.
        public static void Progress_ReportShownBeforeStepsAndAfterBuild()
        {
            DateTime now = new DateTime(2026, 12, 4, 12, 0, 0);
            ProgressEstimate p = new ProgressEstimate(delegate { return now; });
            p.Report("Getting Python");
            Assert.Equal("Getting Python", p.Title, "before the steps");
            p.Update(P(3, 6, "stage", "trees"));
            p.Report("noise");
            Assert.Equal("Trees and forest", p.Title, "during the steps the step name stays");
            BuildEvent ok = new BuildEvent();
            ok.Kind = "ok";
            p.Update(ok);
            Assert.Equal(100.0, p.Percent, "done");
            Assert.True(p.Finished, "finished");
            p.Report("Close DiRT Rally 2.0 to finish");
            Assert.Equal("Close DiRT Rally 2.0 to finish", p.Title, "after the build the report shows");
        }

        public static void Progress_UnknownPartFallsBackToStepIndex()
        {
            DateTime now = new DateTime(2026, 12, 4, 12, 0, 0);
            ProgressEstimate p = new ProgressEstimate(delegate { return now; });
            p.Update(P(2, 4, "newstep", "part"));
            Assert.Equal(25.0, p.Percent, "(i-1)/n");
            Assert.Equal("newstep", p.Title, "raw id when unknown");
        }
    }
}
