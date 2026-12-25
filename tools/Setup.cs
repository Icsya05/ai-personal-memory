using System;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Windows.Forms;

class Setup {
    [STAThread]
    static int Main(string[] args) {
        bool silent = Array.IndexOf(args, "/silent") >= 0;
        try {
            string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Programs\Shiyi\0.7.0-preview.6");
            Directory.CreateDirectory(root);
            using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("Bundle"))
            using (var archive = new ZipArchive(stream, ZipArchiveMode.Read)) {
                const string prefix = "PersonalMemory/";
                foreach (var entry in archive.Entries) {
                    if (!entry.FullName.StartsWith(prefix, StringComparison.Ordinal)) throw new InvalidDataException();
                    string path = Path.GetFullPath(Path.Combine(root, entry.FullName.Substring(prefix.Length)));
                    if (!path.StartsWith(root + "\\", StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException();
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    entry.ExtractToFile(path, true);
                }
            }
            string app = Path.Combine(root, "拾忆.exe");
            dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
            foreach (var folder in new[]{Environment.SpecialFolder.DesktopDirectory, Environment.SpecialFolder.Programs}) {
                string link = Path.Combine(Environment.GetFolderPath(folder), "拾忆.lnk");
                dynamic shortcut = shell.CreateShortcut(link);
                shortcut.TargetPath = app;
                shortcut.WorkingDirectory = root;
                shortcut.Arguments = "";
                shortcut.IconLocation = app + ",0";
                shortcut.Save();
            }
            if (!silent) MessageBox.Show("安装完成。双击桌面的「拾忆」打开记忆库。", "拾忆");
            return 0;
        } catch(Exception e) {
            if (!silent) MessageBox.Show("请关闭正在使用的同版本拾忆后重试。\n" + e.Message, "安装未完成");
            return 1;
        }
    }
}
