using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("非固定资产验收单工具（网页版）")]
[assembly: AssemblyVersion("1.0.0.0")]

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
            string script = Path.Combine(folder, "web_app.py");
            string dependencies = Path.Combine(folder, "ocr-deps");
            if (!File.Exists(python) || !File.Exists(script) ||
                !File.Exists(Path.Combine(folder, "web.html")) || !File.Exists(Path.Combine(folder, "web.js")) ||
                !File.Exists(Path.Combine(dependencies, "pypdfium2_raw", "pdfium.dll")))
                throw new IOException("软件文件不完整，请重新安装。");
            var process = new ProcessStartInfo(python, checking
                ? "-E -B -c \"import web_app, tkinter, pypdfium2, cv2, onnxruntime, xlsxwriter\""
                : "-E -B \"" + script + "\"");
            process.WorkingDirectory = folder;
            process.UseShellExecute = false;
            process.CreateNoWindow = true;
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
            if (!checking) MessageBox.Show(error.Message, "验收单工具（网页版）");
            return 1;
        }
    }

}
