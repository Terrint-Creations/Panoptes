// Panoptes.exe - a tiny native launcher for the desktop app.
// In the ready-to-run download it starts the Python runtime shipped next to it (runtime\pythonw.exe).
// In a source install it starts the installed Panoptes package with your own pythonw. Either way there is no
// self-extracting interpreter (what PyInstaller does), so antivirus ML heuristics have nothing to object to.
using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("Panoptes")]
[assembly: System.Reflection.AssemblyProduct("Panoptes OSINT")]
[assembly: System.Reflection.AssemblyDescription("Panoptes desktop app launcher")]
[assembly: System.Reflection.AssemblyCompany("Terrint Creations")]
[assembly: System.Reflection.AssemblyCopyright("Copyright (C) 2026 Terrint Creations. GPL-3.0-or-later.")]
[assembly: System.Reflection.AssemblyVersion("1.5.0.0")]
[assembly: System.Reflection.AssemblyFileVersion("1.5.0.0")]
[assembly: System.Reflection.AssemblyInformationalVersion("1.5.0")]

static class Launcher
{
    const string BakedPython = "@@PYTHONW@@";
    const string Repo = "@@REPO@@";

    // The first match in the PATH folders - never the current folder.
    static string OnPath(string name)
    {
        foreach (string dir in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';'))
        {
            try
            {
                string d = dir.Trim().Trim('"');
                if (d.Length == 0 || !Path.IsPathRooted(d)) continue;
                string full = Path.Combine(d, name);
                if (File.Exists(full)) return full;
            }
            catch (ArgumentException) { }
        }
        return null;
    }

    [STAThread]
    static void Main(string[] args)
    {
        string extra = string.Join(" ", Array.ConvertAll(args, a => "\"" + a.Replace("\"", "") + "\""));
        string here = AppDomain.CurrentDomain.BaseDirectory;
        string portable = Path.Combine(here, "runtime", "pythonw.exe");
        bool isPortable = File.Exists(portable);
        string workDir = isPortable ? here : (Directory.Exists(Repo) ? Repo : Environment.CurrentDirectory);
        string[] candidates = isPortable ? new[] { portable }
                                         : new[] { BakedPython, OnPath("pythonw.exe"), OnPath("pyw.exe") };
        foreach (string exe in candidates)
        {
            try
            {
                // only full paths: a bare name would let Windows pick up a python from the current folder
                if (exe == null || exe.StartsWith("@@") || !Path.IsPathRooted(exe) || !File.Exists(exe)) continue;
                // -P: never import from the working folder, so a stray .py file there can't run as Panoptes
                var psi = new ProcessStartInfo(exe, "-P -m panoptes.gui " + extra)
                {
                    UseShellExecute = false,
                    WorkingDirectory = workDir,
                };
                Process p = Process.Start(psi);
                // If Python starts but Panoptes can't import, it exits almost immediately - tell the user why.
                if (p != null && p.WaitForExit(5000) && p.ExitCode != 0)
                {
                    MessageBox.Show("Panoptes failed to start (exit code " + p.ExitCode + ").\n\n" +
                        (isPortable ? "Try downloading Panoptes again - the runtime folder may be incomplete.\n\n"
                                    : "Check that it's installed:\n    pip install -e \"" + Repo + "[all]\"\n\n") +
                        "Logs: %USERPROFILE%\\.panoptes\\logs", "Panoptes", MessageBoxButtons.OK, MessageBoxIcon.Error);
                }
                return;
            }
            catch (Exception) { }
        }
        MessageBox.Show("Panoptes needs Python 3.11+ with the Panoptes package installed.\n\n" +
            "    pip install -e \"" + Repo + "[all]\"", "Panoptes", MessageBoxButtons.OK, MessageBoxIcon.Error);
    }
}
