using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

internal static class WindowsLauncher
{
    private const string Title = "中国铁路12306铁路发票改名助手";

    [STAThread]
    private static void Main()
    {
        try
        {
            string cache = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "RailwayReceiptRenamer", "releases");
            Directory.CreateDirectory(cache);
            string bundle = Path.Combine(cache, BuildInfo.BundleId);
            using (var mutex = new Mutex(false, @"Local\RailwayReceiptRenamer-" + BuildInfo.BundleId))
            {
                bool acquired;
                try
                {
                    acquired = mutex.WaitOne(TimeSpan.FromMinutes(2));
                }
                catch (AbandonedMutexException)
                {
                    acquired = true;
                }
                if (!acquired)
                    throw new IOException("等待程序解包超时，请稍后再试。");
                try
                {
                    if (!Directory.Exists(bundle))
                        ExtractBundle(cache, bundle);
                }
                finally
                {
                    mutex.ReleaseMutex();
                }
            }

            string script = Path.Combine(bundle, "app", "launcher.py");
            var start = new ProcessStartInfo(
                Path.Combine(bundle, "runtime", "pythonw.exe"), "-E -s \"" + script + "\"");
            start.WorkingDirectory = bundle;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            using (Process app = Process.Start(start)) { }
        }
        catch (Exception error)
        {
            string logs = Environment.GetEnvironmentVariable("RAILWAY_DIAGNOSTICS_DIR");
            if (String.IsNullOrEmpty(logs))
                logs = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "RailwayReceiptRenamer", "logs");
            try
            {
                Directory.CreateDirectory(logs);
                File.AppendAllText(Path.Combine(logs, "windows-launcher.log"),
                    DateTime.Now.ToString("O") + Environment.NewLine + error + Environment.NewLine);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            MessageBox.Show("无法启动应用。\n\n" + error.Message, Title,
                MessageBoxButtons.OK, MessageBoxIcon.Error);
            Environment.ExitCode = 1;
        }
    }

    private static void ExtractBundle(string cache, string destination)
    {
        string name = ".staging-" + Guid.NewGuid().ToString("N");
        string staging = Path.Combine(cache, name);
        bool useSystemRuntime = HasRuntime("vcruntime140.dll") && HasRuntime("vcruntime140_1.dll");
        try
        {
            Directory.CreateDirectory(staging);
            string prefix = staging + Path.DirectorySeparatorChar;
            using (Stream payload = Assembly.GetExecutingAssembly().GetManifestResourceStream("runtime.zip"))
            {
                if (payload == null)
                    throw new IOException("程序内缺少运行文件。");
                using (var archive = new ZipArchive(payload, ZipArchiveMode.Read))
                {
                    foreach (ZipArchiveEntry entry in archive.Entries)
                    {
                        if (useSystemRuntime && (entry.FullName == "runtime/vcruntime140.dll"
                                             || entry.FullName == "runtime/vcruntime140_1.dll"))
                            continue;
                        string target = Path.GetFullPath(Path.Combine(staging, entry.FullName));
                        if (!target.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                            throw new IOException("程序内的文件路径无效。");
                        if (entry.Name.Length == 0)
                        {
                            Directory.CreateDirectory(target);
                            continue;
                        }
                        Directory.CreateDirectory(Path.GetDirectoryName(target));
                        using (Stream input = entry.Open())
                        using (Stream output = new FileStream(target, FileMode.CreateNew, FileAccess.Write))
                            input.CopyTo(output);
                    }
                }
            }
            Directory.Move(staging, destination);
        }
        finally
        {
            try
            {
                if (Directory.Exists(staging))
                    Directory.Delete(staging, true);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }

    private static bool HasRuntime(string name)
    {
        string path = Path.Combine(Environment.SystemDirectory, name);
        if (!File.Exists(path))
            return false;
        FileVersionInfo version = FileVersionInfo.GetVersionInfo(path);
        return version.FileMajorPart == 14 && version.FileMinorPart >= 42;
    }
}
