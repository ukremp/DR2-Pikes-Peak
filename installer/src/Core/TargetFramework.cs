// csc does not write this attribute by itself. Without it .NET runs the exe in its old compatibility mode, where
// HTTPS defaults to SSL 3 and TLS 1.0 and GitHub refuses every connection. With it, Windows picks TLS 1.2 or 1.3.
[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8", FrameworkDisplayName = ".NET Framework 4.8")]
