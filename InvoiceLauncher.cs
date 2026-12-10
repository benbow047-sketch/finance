using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class InvoiceLauncher
{
    [STAThread]
    private static int Main(string[] args)
    {
        bool checking = args.Length == 1 && args[0] == "--check-components";
        try
        {
            string folder = AppDomain.CurrentDomain.BaseDirectory;
            string python = Path.Combine(folder, "runtime", checking ? "python.exe" : "pythonw.exe");
            string script = Path.Combine(folder, "app.py");
            string dependencies = Path.Combine(folder, "ocr-deps");
            if (!File.Exists(python) || !File.Exists(script) ||
                !File.Exists(Path.Combine(dependencies, "pypdfium2_raw", "pdfium.dll")))
                throw new IOException("软件文件不完整，请重新安装。");
            var process = new ProcessStartInfo(python, checking
                ? "-c \"import tkinter, pypdfium2\""
                : "\"" + script + "\"");
            process.WorkingDirectory = folder;
            process.UseShellExecute = false;
            process.CreateNoWindow = true;
            process.EnvironmentVariables["PYTHONPATH"] = dependencies;
            process.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
            using (var child = Process.Start(process))
            {
                if (checking)
                {
                    child.WaitForExit();
                    return child.ExitCode;
                }
            }
            return 0;
        }
        catch (Exception error)
        {
            if (!checking) MessageBox.Show(error.Message, "验收单工具");
            return 1;
        }
    }

}
