using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

internal static class Launcher
{
    [DllImport("kernel32.dll")]
    private static extern uint GetConsoleProcessList([Out] uint[] ids, uint capacity);

    private static int Run(string[] args)
    {
        if (args.Length > 1 || (args.Length == 1 &&
            args[0] != "--check" && args[0] != "--init-only" && args[0] != "--help"))
        {
            Console.Error.WriteLine("Usage: backend.exe [--check | --init-only | --help]");
            Console.Error.WriteLine("请使用 AstrBot WebUI。此版本不支持旧桌面端的 --host 或 --port 参数。");
            Console.Error.WriteLine("Use the AstrBot WebUI. Legacy desktop --host and --port options are unsupported.");
            return 2;
        }

        string root = AppDomain.CurrentDomain.BaseDirectory;
        if (args.Length == 1 && args[0] == "--help")
        {
            Console.WriteLine("backend.exe [--check | --init-only | --help]");
            Console.WriteLine("启动 AstrBot / Start AstrBot at http://127.0.0.1:6185/");
            Console.WriteLine("--check      首次安装并自检 / Set up and verify without starting a server");
            Console.WriteLine("--init-only  初始化数据和插件 / Prepare data and plugin without starting a server");
            return 0;
        }
        string script = Path.Combine(root, "bootstrap.py");
        if (!File.Exists(script))
        {
            Console.Error.WriteLine("请完整解压 Windows 压缩包。Extract the complete Windows ZIP.");
            return 1;
        }
        string python = Installer.Prepare(root);

        var start = new ProcessStartInfo
        {
            FileName = python,
            Arguments = "-I -B -X utf8 \"" + script + "\"" + (args.Length == 1 ? " " + args[0] : ""),
            WorkingDirectory = root,
            UseShellExecute = false
        };
        // Ctrl+C reaches both processes through the shared console. Wait for AstrBot to shut down.
        Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs e) { e.Cancel = true; };
        using (Process child = Process.Start(start))
        {
            child.WaitForExit();
            return child.ExitCode;
        }
    }

    private static int Main(string[] args)
    {
        if (!Console.IsOutputRedirected)
            Console.OutputEncoding = new UTF8Encoding(false);
        bool ownConsole = args.Length == 0 && !Console.IsInputRedirected &&
            !Console.IsOutputRedirected && !Console.IsErrorRedirected &&
            GetConsoleProcessList(new uint[2], 2) == 1;

        int result;
        try
        {
            result = Run(args);
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine("无法启动 AstrBot。Could not start AstrBot. " + ex.Message);
            result = 1;
        }
        if (result != 0 && ownConsole)
        {
            Console.Error.WriteLine("按 Enter 键退出。Press Enter to exit.");
            Console.ReadLine();
        }
        return result;
    }
}
