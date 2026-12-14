using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("非固定资产验收单工具（网页版）")]
[assembly: AssemblyDescription("非固定资产验收单工具网页版安装程序")]
[assembly: AssemblyVersion("1.0.2.0")]

public static class InvoiceInstaller
{
    private const string AppName = "非固定资产验收单工具（网页版）";
    private const string DataFolder = "非固定资产验收单工具-网页版";
    private const string LaunchName = "InvoiceLauncher.exe";

    [STAThread]
    private static void Main()
    {
        if (MessageBox.Show("将为当前 Windows 用户安装网页版，并添加桌面和开始菜单快捷方式。",
            AppName, MessageBoxButtons.OKCancel, MessageBoxIcon.Information) != DialogResult.OK) return;
        try
        {
            string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string launcher = InstallInto(Assembly.GetExecutingAssembly(), Path.Combine(local, DataFolder));
            string programs = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
            CreateShortcut(Path.Combine(programs, AppName + ".lnk"), launcher);
            string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
            CreateShortcut(Path.Combine(desktop, AppName + ".lnk"), launcher);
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
        string installed = Path.Combine(root, "app-" + packageVersion.ToString(3));
        string launcher = Path.Combine(installed, LaunchName);
        if (HasApplicationFiles(installed))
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
            if (!HasApplicationFiles(staging))
                throw new IOException("安装包缺少必要文件。");
            Directory.Move(staging, installed);
            return launcher;
        }
        finally
        {
            if (Directory.Exists(staging) && Path.GetDirectoryName(staging) == root)
                Directory.Delete(staging, true);
        }
    }

    private static bool HasApplicationFiles(string folder)
    {
        return File.Exists(Path.Combine(folder, LaunchName)) &&
            File.Exists(Path.Combine(folder, "web_app.py")) &&
            File.Exists(Path.Combine(folder, "web.html")) &&
            File.Exists(Path.Combine(folder, "web.js")) &&
            File.Exists(Path.Combine(folder, "finance.ico")) &&
            File.Exists(Path.Combine(folder, "runtime", "pythonw.exe")) &&
            File.Exists(Path.Combine(folder, "ocr-deps", "pypdfium2_raw", "pdfium.dll"));
    }

    private static void CreateShortcut(string link, string launcher)
    {
        string directory = Path.GetDirectoryName(launcher);
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic shortcut = shell.CreateShortcut(link);
        shortcut.TargetPath = launcher;
        shortcut.Arguments = String.Empty;
        shortcut.WorkingDirectory = directory;
        shortcut.IconLocation = Path.Combine(directory, "finance.ico") + ",0";
        shortcut.Description = "上传发票并生成非固定资产验收单";
        shortcut.Save();
    }
}
