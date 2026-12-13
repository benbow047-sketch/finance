using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("非固定资产验收单工具")]
[assembly: AssemblyDescription("非固定资产验收单工具安装程序")]
[assembly: AssemblyVersion("1.11.19.0")]

public static class InvoiceInstaller
{
    private const string AppName = "非固定资产验收单工具";
    private const string LaunchName = "InvoiceLauncher.exe";

    [STAThread]
    private static void Main()
    {
        if (MessageBox.Show("将为当前 Windows 用户安装验收单工具，并添加开始菜单快捷方式。",
            AppName, MessageBoxButtons.OKCancel, MessageBoxIcon.Information) != DialogResult.OK) return;
        try
        {
            string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string launcher = InstallInto(Assembly.GetExecutingAssembly(), Path.Combine(local, AppName));
            string programs = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
            CreateShortcut(Path.Combine(programs, AppName + ".lnk"), launcher);
            if (MessageBox.Show("已安装。现在打开验收单工具吗？", AppName,
                MessageBoxButtons.YesNo, MessageBoxIcon.Information) == DialogResult.Yes)
                Process.Start(launcher);
        }
        catch (Exception error)
        {
            MessageBox.Show("安装未完成。\n" + error.Message, AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    public static string InstallInto(Assembly assembly, string root)
    {
        root = Path.GetFullPath(root);
        Directory.CreateDirectory(root);
        Version packageVersion = assembly.GetName().Version;
        string installed = Path.Combine(root, "app-" + packageVersion.ToString(packageVersion.Build == 0 ? 2 : 3));
        string launcher = Path.Combine(installed, LaunchName);
        if (File.Exists(launcher) && File.Exists(Path.Combine(installed, "app.py")) &&
            File.Exists(Path.Combine(installed, "archive.py")))
            return launcher;

        string staging = Path.GetFullPath(Path.Combine(root, ".install-" + Guid.NewGuid().ToString("N")));
        string stagePrefix = staging + Path.DirectorySeparatorChar;
        Directory.CreateDirectory(staging);
        try
        {
            using (Stream payload = assembly.GetManifestResourceStream("InvoiceApp.zip"))
            using (var archive = new ZipArchive(payload, ZipArchiveMode.Read))
            {
                const string prefix = "验收单工具/";
                foreach (ZipArchiveEntry entry in archive.Entries)
                {
                    if (!entry.FullName.StartsWith(prefix, StringComparison.Ordinal) || entry.Name.Length == 0)
                        continue;
                    string target = Path.GetFullPath(Path.Combine(staging, entry.FullName.Substring(prefix.Length)));
                    if (!target.StartsWith(stagePrefix, StringComparison.OrdinalIgnoreCase))
                        throw new IOException("安装包包含无效路径。");
                    Directory.CreateDirectory(Path.GetDirectoryName(target));
                    entry.ExtractToFile(target);
                }
            }
            if (!File.Exists(Path.Combine(staging, "archive.py")) ||
                !File.Exists(Path.Combine(staging, "runtime", "pythonw.exe")) ||
                !File.Exists(Path.Combine(staging, "ocr-deps", "pypdfium2_raw", "pdfium.dll")))
                throw new IOException("安装包缺少必要文件。");
            using (Stream executable = assembly.GetManifestResourceStream(LaunchName))
            using (FileStream output = File.Create(Path.Combine(staging, LaunchName)))
                executable.CopyTo(output);
            const string settings = "归档设置.json";
            foreach (string version in new[] { "app-1.11.18", "app-1.11.17", "app-1.11.16", "app-1.11.15", "app-1.11.14", "app-1.11.13", "app-1.11.12", "app-1.11.11", "app-1.11.10", "app-1.11.9", "app-1.11.8", "app-1.11.7", "app-1.11.6", "app-1.11.5", "app-1.11.4", "app-1.11.3", "app-1.11.2", "app-1.11.1", "app-1.11", "app-1.10", "app-1.9", "app-1.8", "app-1.7", "app-1.6", "app-1.5", "app-1.4", "app-1.3", "app-1.2", "app-1.1", "app-1.0" })
            {
                string previous = Path.Combine(root, version, settings);
                if (!File.Exists(previous)) continue;
                File.Copy(previous, Path.Combine(staging, settings));
                break;
            }
            Directory.Move(staging, installed);
            return launcher;
        }
        finally
        {
            if (Directory.Exists(staging) && Path.GetDirectoryName(staging) == root)
                Directory.Delete(staging, true);
        }
    }

    private static void CreateShortcut(string link, string launcher)
    {
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic shortcut = shell.CreateShortcut(link);
        shortcut.TargetPath = launcher;
        shortcut.WorkingDirectory = Path.GetDirectoryName(launcher);
        shortcut.IconLocation = launcher + ",0";
        shortcut.Description = "上传发票并生成非固定资产验收单";
        shortcut.Save();
    }
}
