@echo off
rem Builds bin\PikesPeakInstaller.exe and bin\Tests.exe with the .NET Framework 4 C# compiler (C# 5).
rem The window is WPF: its XAML files are embedded as resources and loaded at start-up (no XAML build task needed).
setlocal
set CSC=%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe
set FW=%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319
if "%TMP%"=="" set TMP=%TEMP%
cd /d "%~dp0"
if not exist bin mkdir bin
set REFS=/r:"%FW%\System.Web.Extensions.dll" /r:"%FW%\System.Net.Http.dll" /r:"%FW%\System.IO.Compression.dll" /r:"%FW%\System.IO.Compression.FileSystem.dll" /r:"%FW%\System.Windows.Forms.dll" /r:"%FW%\System.Drawing.dll"
set WPF=/r:"%FW%\WPF\PresentationFramework.dll" /r:"%FW%\WPF\PresentationCore.dll" /r:"%FW%\WPF\WindowsBase.dll" /r:"%FW%\System.Xaml.dll"
set XAML=/resource:src\Ui\Theme.xaml,Theme.xaml /resource:src\Ui\MainWindow.xaml,MainWindow.xaml /resource:app.ico,app.ico
if exist src\Ui\Dialog.xaml set XAML=%XAML% /resource:src\Ui\Dialog.xaml,Dialog.xaml
set UIT=src\Ui\XamlAssets.cs
if exist src\Ui\Dialog.cs set UIT=%UIT% src\Ui\Dialog.cs
"%CSC%" /nologo /codepage:65001 /target:winexe /win32manifest:app.manifest /win32icon:app.ico /out:bin\PikesPeakInstaller.exe %REFS% %WPF% %XAML% /recurse:src\*.cs
if errorlevel 1 exit /b 1
"%CSC%" /nologo /codepage:65001 /target:exe /main:PikesPeak.TestHarness /out:bin\Tests.exe %REFS% %WPF% %XAML% src\Core\*.cs %UIT% tests\*.cs
if errorlevel 1 exit /b 1
exit /b 0
