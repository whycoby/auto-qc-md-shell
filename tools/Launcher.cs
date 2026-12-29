using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("美的平台自动填质检报告（单文件版）")]
[assembly: AssemblyProduct("美的平台自动填质检报告")]
[assembly: AssemblyDescription("单文件交付启动器：首次运行自动释放到本机用户目录并启动主程序")]
[assembly: AssemblyVersion("2026.12.24.15")]
[assembly: AssemblyFileVersion("2026.12.24.15")]

static class Program
{
    // 每次重新打包时更新；用于判断本机已释放的文件是否与当前单文件版本一致
    const string PayloadVersion = "5EA18DC990CF";
    const string ResourceName = "payload.zip";
    const string MutexName = "Local\\MideaInspectionSingleFileLauncher";
    const string LauncherDirEnv = "MIDEA_LAUNCHER_DIR";

    // 这些是用户会修改/积累的数据：首次释放，升级时保留本机已有版本。
    // 规则已外置到 payload 内的 user_data_rules.txt（支持 * ? 通配符，每行一条、# 开头为注释），
    // 以后新增用户数据文件只需在 rules 文件里加一行，无需重新编译 Launcher；下面仅作缺省兜底。
    const string RulesEntryName = "user_data_rules.txt";
    static readonly string[] DefaultDataRules = new string[]
    {
        "material_specs.json",
        "credentials.json",
        "platform_items.json",
        "ledger.csv",
        "*.local.json",
        "*.user.json",
        "userdata/*"
    };

    [STAThread]
    static int Main(string[] args)
    {
        string baseDir;
        string overrideHome = Environment.GetEnvironmentVariable("MIDEA_LAUNCHER_HOME");
        if (!string.IsNullOrEmpty(overrideHome))
        {
            baseDir = overrideHome;
        }
        else
        {
            string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (string.IsNullOrEmpty(local)) local = Environment.GetEnvironmentVariable("LOCALAPPDATA");
            if (string.IsNullOrEmpty(local)) local = Environment.GetEnvironmentVariable("TEMP");
            baseDir = Path.Combine(local, "MideaInspection");
        }

        try
        {
            Directory.CreateDirectory(baseDir);
            if (NeedsExtract(baseDir))
            {
                ExtractPayload(baseDir);
            }

            // 物料填表数据外置策略统一由 Python 运行时（midea_core.paths）处理；
            // 启动器只把单文件 exe 所在目录传给运行时，不判断/复制规格表。
            string launcherDir = GetLauncherDirectory();

            string exe = Path.Combine(baseDir, "midea_inspection.exe");
            if (!File.Exists(exe))
            {
                throw new FileNotFoundException("释放后的主程序不存在：" + exe);
            }

            ProcessStartInfo psi = new ProcessStartInfo();
            psi.FileName = exe;
            psi.Arguments = JoinArguments(args);
            psi.WorkingDirectory = baseDir;
            psi.UseShellExecute = false;
            if (!string.IsNullOrEmpty(launcherDir))
            {
                psi.EnvironmentVariables[LauncherDirEnv] = launcherDir;
            }
            Process.Start(psi);
            return 0;
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                "启动失败：" + ex.Message + "\r\n\r\n" +
                "如果程序正在运行，请先关闭已打开的窗口再重新双击本文件；\r\n" +
                "如果被杀毒软件拦截，请允许本程序运行后重试。\r\n\r\n" +
                "释放目录：" + baseDir,
                "美的平台自动填质检报告",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error);
            return 1;
        }
    }

    static string GetLauncherDirectory()
    {
        try
        {
            string loc = Assembly.GetExecutingAssembly().Location;
            if (!string.IsNullOrEmpty(loc))
            {
                string dir = Path.GetDirectoryName(Path.GetFullPath(loc));
                if (!string.IsNullOrEmpty(dir)) return dir;
            }
        }
        catch
        {
        }
        try
        {
            return Path.GetDirectoryName(Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory));
        }
        catch
        {
            return "";
        }
    }

    static bool NeedsExtract(string baseDir)
    {
        try
        {
            string exe = Path.Combine(baseDir, "midea_inspection.exe");
            string core = Path.Combine(Path.Combine(baseDir, "midea_core"), "__init__.py");
            string specEditor = Path.Combine(baseDir, "spec_editor.py");
            string editorCore = Path.Combine(baseDir, "editor_core.py");
            string marker = Path.Combine(baseDir, ".payload_version");
            if (!File.Exists(exe) || !File.Exists(core) || !File.Exists(specEditor) || !File.Exists(editorCore)) return true;
            if (!File.Exists(marker)) return true;
            string ver = File.ReadAllText(marker, Encoding.UTF8).Trim();
            return !string.Equals(ver, PayloadVersion, StringComparison.Ordinal);
        }
        catch
        {
            return true;
        }
    }

    static void ExtractPayload(string baseDir)
    {
        bool lockTaken = false;
        Mutex mutex = new Mutex(false, MutexName);
        try
        {
            try
            {
                lockTaken = mutex.WaitOne(TimeSpan.FromSeconds(60));
            }
            catch (AbandonedMutexException)
            {
                lockTaken = true;
            }
            if (!lockTaken) throw new IOException("另一个启动过程正在释放文件，请稍后重试。");

            // 等锁期间可能已被另一个进程释放完毕
            if (!NeedsExtract(baseDir)) return;

            string rootFull = Path.GetFullPath(baseDir).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream(ResourceName))
            {
                if (stream == null) throw new InvalidOperationException("单文件内部缺少运行资源（payload.zip）。");
                using (ZipArchive zip = new ZipArchive(stream, ZipArchiveMode.Read))
                {
                    string[] dataRules = LoadDataRules(zip);
                    foreach (ZipArchiveEntry entry in zip.Entries)
                    {
                        string rel = entry.FullName.Replace('\\', '/');
                        if (rel.Length == 0 || rel.EndsWith("/")) continue;

                        string dest = Path.GetFullPath(Path.Combine(baseDir, rel.Replace('/', Path.DirectorySeparatorChar)));
                        if (!dest.StartsWith(rootFull, StringComparison.OrdinalIgnoreCase))
                        {
                            throw new IOException("压缩包内路径非法：" + rel);
                        }
                        if (IsDataFile(rel, dataRules) && File.Exists(dest))
                        {
                            // 保留用户已修改的规格、凭据、平台缓存与其它用户数据
                            continue;
                        }
                        string dir = Path.GetDirectoryName(dest);
                        if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
                        using (Stream input = entry.Open())
                        using (FileStream output = new FileStream(dest, FileMode.Create, FileAccess.Write, FileShare.None))
                        {
                            input.CopyTo(output);
                        }
                        try
                        {
                            File.SetLastWriteTime(dest, entry.LastWriteTime.DateTime);
                        }
                        catch
                        {
                        }
                    }
                }
            }

            string markerPath = Path.Combine(baseDir, ".payload_version");
            File.WriteAllText(markerPath, PayloadVersion, new UTF8Encoding(false));
        }
        finally
        {
            if (lockTaken)
            {
                try { mutex.ReleaseMutex(); } catch { }
            }
            mutex.Close();
        }
    }

    static string[] LoadDataRules(ZipArchive zip)
    {
        var rules = new System.Collections.Generic.List<string>();
        foreach (string r in DefaultDataRules)
        {
            if (!string.IsNullOrEmpty(r)) rules.Add(r);
        }
        try
        {
            ZipArchiveEntry rulesEntry = null;
            foreach (ZipArchiveEntry e in zip.Entries)
            {
                string name = e.FullName.Replace('\\', '/').TrimStart('/');
                if (string.Equals(name, RulesEntryName, StringComparison.OrdinalIgnoreCase))
                {
                    rulesEntry = e;
                    break;
                }
            }
            if (rulesEntry != null)
            {
                using (StreamReader sr = new StreamReader(rulesEntry.Open(), Encoding.UTF8))
                {
                    string line;
                    while ((line = sr.ReadLine()) != null)
                    {
                        line = line.Trim();
                        if (line.Length == 0 || line.StartsWith("#")) continue;
                        rules.Add(line.Replace('\\', '/').TrimStart('/'));
                    }
                }
            }
        }
        catch
        {
            // 规则文件损坏时退回缺省规则，不影响升级
        }
        return rules.ToArray();
    }

    static bool IsDataFile(string rel, string[] rules)
    {
        string norm = rel.Replace('\\', '/').TrimStart('/');
        for (int i = 0; i < rules.Length; i++)
        {
            if (GlobMatch(rules[i], norm)) return true;
        }
        return false;
    }

    // 大小写不敏感的通配符匹配（* 匹配任意多个字符含 /，? 匹配单个字符），不依赖正则库
    static bool GlobMatch(string pattern, string text)
    {
        if (string.IsNullOrEmpty(pattern)) return false;
        pattern = pattern.ToLowerInvariant();
        text = (text ?? "").ToLowerInvariant();
        int p = 0, t = 0, star = -1, mark = 0;
        while (t < text.Length)
        {
            if (p < pattern.Length && (pattern[p] == '?' || pattern[p] == text[t]))
            {
                p++; t++;
            }
            else if (p < pattern.Length && pattern[p] == '*')
            {
                star = p++;
                mark = t;
            }
            else if (star != -1)
            {
                p = star + 1;
                t = ++mark;
            }
            else
            {
                return false;
            }
        }
        while (p < pattern.Length && pattern[p] == '*') p++;
        return p == pattern.Length;
    }

    static string JoinArguments(string[] args)
    {
        if (args == null || args.Length == 0) return "";
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < args.Length; i++)
        {
            if (i > 0) sb.Append(' ');
            string a = args[i] ?? "";
            if (a.Length > 0 && a.IndexOfAny(new char[] { ' ', '\t', '"' }) < 0)
            {
                sb.Append(a);
            }
            else
            {
                sb.Append('"');
                sb.Append(a.Replace("\"", "\\\""));
                sb.Append('"');
            }
        }
        return sb.ToString();
    }
}