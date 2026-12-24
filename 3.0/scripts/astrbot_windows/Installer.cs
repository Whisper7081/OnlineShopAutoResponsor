using System;
using System.Diagnostics;
using System.IO;

internal static class Installer
{
    private static void RunUv(string root, string arguments)
    {
        var start = new ProcessStartInfo
        {
            FileName = Path.Combine(root, "tools", "uv.exe"),
            Arguments = "--no-config " + arguments,
            WorkingDirectory = root,
            UseShellExecute = false
        };
        // Keep uv's per-user cache, but never pass shop credentials or install overrides.
        start.EnvironmentVariables.Clear();
        foreach (string name in new[] {
            "SystemRoot", "WINDIR", "SystemDrive", "COMSPEC", "PATH", "PATHEXT",
            "PROCESSOR_ARCHITECTURE", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
            "PROGRAMDATA", "PROGRAMFILES", "TEMP", "TMP", "UV_CACHE_DIR",
            "UV_PYTHON_INSTALL_DIR", "UV_OFFLINE"
        })
        {
            string value = Environment.GetEnvironmentVariable(name);
            if (!String.IsNullOrEmpty(value))
                start.EnvironmentVariables[name] = value;
        }
        using (Process process = Process.Start(start))
        {
            process.WaitForExit();
            if (process.ExitCode != 0)
                throw new InvalidOperationException(
                    "安装未完成，请检查网络和磁盘空间后重试。Check network and disk space, then retry.");
        }
    }

    private static void RequireFile(string path)
    {
        if (!File.Exists(path))
            throw new FileNotFoundException(
                "文件缺失，请完整解压至新目录。Missing file. Extract into a fresh folder. " + path);
    }

    private static void Install(string root, string dir, string version, string requirements)
    {
        string target = Path.Combine(root, dir);
        string python = Path.Combine(dir, "Scripts", "python.exe");
        Console.WriteLine("正在准备 / Preparing " + dir + " (Python " + version + ")");
        if (!Directory.Exists(target))
        {
            // A failed Python download must not leave a half-created environment in place.
            string temporary = ".venv-" + Guid.NewGuid().ToString("N");
            RunUv(root, "venv --no-project --managed-python --relocatable --python "
                + version + " " + temporary);
            Directory.Move(Path.Combine(root, temporary), target);
        }
        if ((File.GetAttributes(target) & FileAttributes.ReparsePoint) != 0)
            throw new IOException("请使用本地目录。Unexpected directory link: " + dir);
        RequireFile(Path.Combine(target, "pyvenv.cfg"));
        RequireFile(Path.Combine(root, python));
        RunUv(root, "pip install --python " + python + " --require-hashes -r tools\\"
            + requirements);
    }

    public static string Prepare(string root)
    {
        root = Path.GetFullPath(root);
        string offline = Path.Combine(root, "runtime", "python.exe");
        string offlineSdk = Path.Combine(root, "sdk", "python.exe");
        if (File.Exists(offline) || File.Exists(offlineSdk))
        {
            RequireFile(offline);
            RequireFile(offlineSdk);
            return offline;
        }

        string host = Path.Combine(root, "runtime", "Scripts", "python.exe");
        string sdk = Path.Combine(root, "sdk", "Scripts", "python.exe");
        string pending = Path.Combine(root, ".install-pending");
        string ready = Path.Combine(root, ".install-ready");
        if (!File.Exists(ready))
        {
            FileStream handle;
            try
            {
                handle = File.Open(Path.Combine(root, ".install-lock"),
                    FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
            }
            catch (IOException)
            {
                throw new IOException(
                    "安装正在进行或目录不可写。Installation in progress or folder unavailable.");
            }
            using (handle)
            {
                if (!File.Exists(ready))
                {
                    foreach (string name in new[] { "uv.exe", "host.txt", "sdk.txt" })
                        RequireFile(Path.Combine(root, "tools", name));
                    if (!File.Exists(pending))
                    {
                        foreach (string dir in new[] { "runtime", "sdk" })
                            if (Directory.Exists(Path.Combine(root, dir)) ||
                                File.Exists(Path.Combine(root, dir)))
                                throw new IOException(
                                    "保留已有目录，请解压到新目录。Existing files kept. Use a fresh folder.");
                        File.Open(pending, FileMode.CreateNew).Dispose();
                    }
                    Console.WriteLine("首次运行需要联网下载依赖。First run downloads dependencies.");
                    Install(root, "runtime", "3.12.14", "host.txt");
                    Install(root, "sdk", "3.11.16", "sdk.txt");
                    File.Move(pending, ready);
                    Console.WriteLine("安装完成。Setup complete.");
                }
            }
        }
        RequireFile(host);
        RequireFile(sdk);
        return host;
    }
}
