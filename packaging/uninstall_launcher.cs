using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        try
        {
            string dir = AppDomain.CurrentDomain.BaseDirectory;
            string target = Path.Combine(dir, "unins000.exe");
            if (!File.Exists(target))
            {
                string[] candidates = Directory.GetFiles(dir, "unins*.exe");
                target = null;
                foreach (string c in candidates)
                {
                    string n = Path.GetFileName(c).ToLowerInvariant();
                    if (n != "卸载程序.exe")
                    {
                        target = c;
                        break;
                    }
                }
            }
            if (target == null)
            {
                MessageBox.Show(
                    "找不到卸载组件（unins000.exe）。\n\n安装目录可能已被移动，或卸载文件已被删除 / 损坏。\n请手动删除本程序所在的文件夹。",
                    "卸载 灵动小鲸", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return 1;
            }
            ProcessStartInfo psi = new ProcessStartInfo(target);
            psi.WorkingDirectory = dir;
            psi.UseShellExecute = true;
            if (args.Length > 0)
            {
                psi.Arguments = string.Join(" ", args);
            }
            Process.Start(psi);
            return 0;
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                "启动卸载程序失败：" + ex.Message + "\n\n请确认当前账户有权限运行卸载程序，或手动删除程序文件夹。",
                "卸载 灵动小鲸", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
