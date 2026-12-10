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
            string python = Path.Combine(folder, "runtime", "pythonw.exe");
            string script = Path.Combine(folder, "app.py");
            string poppler = FindPoppler();
            if (!File.Exists(python) || !File.Exists(script) ||
                !Directory.Exists(Path.Combine(folder, "ocr-deps")))
                throw new IOException("软件文件不完整，请重新安装。");
            if (poppler == null)
                throw new IOException("找不到 PDF 渲染组件。请确认此电脑已安装 Codex 桌面版。");
            if (checking) return 0;
            var process = new ProcessStartInfo(python, Quote(script) + " " + Quote(poppler));
            process.WorkingDirectory = folder;
            process.UseShellExecute = false;
            process.CreateNoWindow = true;
            process.EnvironmentVariables["PYTHONPATH"] = Path.Combine(folder, "ocr-deps");
            process.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
            Process.Start(process).Dispose();
            return 0;
        }
        catch (Exception error)
        {
            if (!checking) MessageBox.Show(error.Message, "验收单工具");
            return 1;
        }
    }

    private static string Quote(string value)
    {
        return "\"" + value + "\"";
    }

    private static string FindPoppler()
    {
        foreach (string part in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';'))
        {
            string directory = part.Trim().Trim('"');
            if (!Path.IsPathRooted(directory)) continue;
            string file = Path.Combine(directory, "pdftoppm.exe");
            if (File.Exists(file)) return file;
        }
        string command = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " +
                         "Get-AppxPackage '*CodexPrimaryRuntime*' | Sort-Object Version -Descending | " +
                         "ForEach-Object { Join-Path $_.InstallLocation 'dependencies\\native\\poppler\\Library\\bin\\pdftoppm.exe' } | " +
                         "Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1";
        var info = new ProcessStartInfo(
            Path.Combine(Environment.SystemDirectory, "WindowsPowerShell", "v1.0", "powershell.exe"),
            "-NoProfile -NonInteractive -Command " + Quote(command));
        info.UseShellExecute = false;
        info.CreateNoWindow = true;
        info.RedirectStandardOutput = true;
        info.StandardOutputEncoding = System.Text.Encoding.UTF8;
        using (var process = Process.Start(info))
        {
            if (!process.WaitForExit(15000))
            {
                process.Kill();
                return null;
            }
            string path = process.StandardOutput.ReadToEnd().Trim();
            return File.Exists(path) ? path : null;
        }
    }
}
