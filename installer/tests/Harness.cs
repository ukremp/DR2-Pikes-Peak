using System;
using System.Collections.Generic;
using System.Reflection;

namespace PikesPeak
{
    public class AssertException : Exception
    {
        public AssertException(string m) : base(m) { }
    }

    public static class Assert
    {
        public static void True(bool c, string m)
        {
            if (!c) throw new AssertException(m);
        }

        public static void Equal(object expected, object actual, string m)
        {
            if (!object.Equals(expected, actual))
                throw new AssertException(m + ": expected <" + expected + "> but was <" + actual + ">");
        }

        public static void Throws<T>(Action a) where T : Exception
        {
            try { a(); }
            catch (T) { return; }
            catch (AggregateException ae)
            {
                foreach (Exception e in ae.Flatten().InnerExceptions)
                    if (e is T) return;
                throw new AssertException("expected " + typeof(T).Name + " but got " + ae.Flatten().InnerException);
            }
            catch (Exception e)
            {
                throw new AssertException("expected " + typeof(T).Name + " but got " + e.GetType().Name + ": " + e.Message);
            }
            throw new AssertException("expected " + typeof(T).Name + " but nothing was thrown");
        }
    }

    public static class TestHarness
    {
        public static int Main(string[] args)
        {
            // BuildRunner_RunsProcess starts Tests.exe as a fake python.exe ("-X utf8 build_all.py ...").
            if (args.Length >= 3 && args[0] == "-X") return FakePython.Run(args);
            int failures = 0, total = 0;
            List<Type> classes = new List<Type>();
            foreach (Type t in Assembly.GetExecutingAssembly().GetTypes())
                if (t.IsClass && t.IsAbstract && t.IsSealed && t.Name.EndsWith("Tests"))
                    classes.Add(t);
            foreach (Type t in classes)
            {
                foreach (MethodInfo m in t.GetMethods(BindingFlags.Public | BindingFlags.Static | BindingFlags.DeclaredOnly))
                {
                    if (m.Name.IndexOf('_') < 0 || m.GetParameters().Length != 0) continue;
                    total++;
                    try
                    {
                        m.Invoke(null, null);
                        Console.WriteLine("PASS " + t.Name + "." + m.Name);
                    }
                    catch (TargetInvocationException e)
                    {
                        failures++;
                        Console.WriteLine("FAIL " + t.Name + "." + m.Name + ": " + e.InnerException.Message);
                    }
                }
            }
            Console.WriteLine(total + " tests, " + failures + " failed");
            return failures;
        }
    }
}
