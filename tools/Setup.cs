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
            if (args.Length == 3 && args[0] == "/silent" && args[1] == "/test-root") {
                InstallForTest(args[2]);
            } else {
                if (args.Length != 0 && !(args.Length == 1 && silent))
                    throw new ArgumentException("无法识别安装参数。");
                Install(
                    Path.Combine(ExistingFolder(Environment.SpecialFolder.LocalApplicationData), @"Programs\Shiyi"),
                    new[] { ExistingFolder(Environment.SpecialFolder.DesktopDirectory),
                            ExistingFolder(Environment.SpecialFolder.Programs) },
                    "");
            }
            if (!silent)
                MessageBox.Show("安装完成。双击桌面上的「拾忆」，或从开始菜单打开。", "拾忆");
            return 0;
        } catch (Exception e) {
            if (!silent)
                MessageBox.Show("安装没有完成。原有记忆和旧版程序可继续使用。\n" + e.Message, "拾忆");
            return 1;
        }
    }

    static string ExistingFolder(Environment.SpecialFolder folder) {
        string path = Environment.GetFolderPath(folder);
        if (String.IsNullOrWhiteSpace(path) || !Directory.Exists(path))
            throw new IOException("无法找到当前用户的安装或快捷方式目录。");
        return path;
    }

    static void InstallForTest(string path) {
        if (!Path.IsPathRooted(path) || !Directory.Exists(path))
            throw new ArgumentException("试装需要一个已存在的独立绝对目录。");
        string root = Path.GetFullPath(path);
        string db = Path.Combine(root, @"PersonalMemory\memory.sqlite3");
        string[] links = { Path.Combine(root, "Desktop"), Path.Combine(root, "StartMenu") };
        foreach (string folder in links) Directory.CreateDirectory(folder);
        Install(Path.Combine(root, @"Programs\Shiyi"), links, "--db \"" + db + "\"");
    }

    static void Install(string baseDir, string[] links, string arguments) {
        Directory.CreateDirectory(baseDir);
        string root = Path.Combine(baseDir, BuildInfo.Version);
        using (new FileStream(Path.Combine(baseDir, ".install.lock"), FileMode.OpenOrCreate,
                              FileAccess.Write, FileShare.None)) {
            string marker=Path.Combine(baseDir,"active-version.txt");
            ReleaseVersion.Validate(BuildInfo.Version);
            if(File.Exists(marker)&&ReleaseVersion.Compare(BuildInfo.Version,File.ReadAllText(marker).Trim())<0)
                throw new IOException("不能安装比当前版本更旧的版本。");
            InstallFiles(root);
            InstallBridge(baseDir,marker);
            CreateShortcuts(root, links, arguments);
        }
    }

    static void InstallBridge(string baseDir,string marker) {
        string launcher=Path.Combine(baseDir,"MemoryMCP.exe");
        // A stable launcher is never overwritten while an AI client may be using it.
        if(!File.Exists(launcher)){
            string temporary=launcher+"."+Guid.NewGuid().ToString("N")+".tmp";
            try{
                using(var input=Assembly.GetExecutingAssembly().GetManifestResourceStream("McpLauncher"))
                using(var output=new FileStream(temporary,FileMode.CreateNew,FileAccess.Write,FileShare.None))input.CopyTo(output);
                File.Move(temporary,launcher);
            }finally{if(File.Exists(temporary))File.Delete(temporary);}
        }
        string next=marker+"."+Guid.NewGuid().ToString("N")+".tmp";
        try{
            File.WriteAllText(next,BuildInfo.Version);
            if(File.Exists(marker))File.Replace(next,marker,null);
            else File.Move(next,marker);
        }finally{if(File.Exists(next))File.Delete(next);}
    }

    static void InstallFiles(string root) {
        string marker = Path.Combine(root, ".bundle-sha256");
        if (Directory.Exists(root)) {
            if (File.Exists(marker) && File.ReadAllText(marker) == BuildInfo.BundleSha256 &&
                File.Exists(Path.Combine(root, "拾忆.exe")) && File.Exists(Path.Combine(root, "MemoryMCP.exe")))
                return;
            throw new IOException("该版本的程序目录已存在，且与此安装包不同或不完整。请保留旧目录并使用其他版本。");
        }
        string stage = Path.Combine(Path.GetDirectoryName(root), ".staging-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        try {
            using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("Bundle"))
            using (var archive = new ZipArchive(stream, ZipArchiveMode.Read)) {
                const string prefix = "PersonalMemory/";
                foreach (var entry in archive.Entries) {
                    if (!entry.FullName.StartsWith(prefix, StringComparison.Ordinal))
                        throw new InvalidDataException("安装包内容无效。");
                    string path = Path.GetFullPath(Path.Combine(stage, entry.FullName.Substring(prefix.Length)));
                    if (!path.StartsWith(stage + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException("安装包路径无效。");
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    entry.ExtractToFile(path, false);
                }
            }
            if (!File.Exists(Path.Combine(stage, "拾忆.exe")) || !File.Exists(Path.Combine(stage, "MemoryMCP.exe")))
                throw new InvalidDataException("安装包缺少启动程序。");
            File.WriteAllText(Path.Combine(stage, ".bundle-sha256"), BuildInfo.BundleSha256);
            Directory.Move(stage, root);
        } finally {
            if (Directory.Exists(stage)) Directory.Delete(stage, true);
        }
    }

    static void CreateShortcuts(string root, string[] folders, string arguments) {
        string app = Path.Combine(root, "拾忆.exe");
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        foreach (string folder in folders) {
            string link = Path.Combine(folder, "拾忆.lnk");
            dynamic shortcut = shell.CreateShortcut(link);
            shortcut.TargetPath = app;
            shortcut.WorkingDirectory = root;
            shortcut.Arguments = arguments;
            shortcut.IconLocation = app + ",0";
            shortcut.Save();
        }
    }
}
