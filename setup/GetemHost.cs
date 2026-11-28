// =====================================================================
//  Icewolf - Getem helper (GetemHost.exe)
//    /serve <browser pid>     started by Icewolf's browser script (getem-tab.js): runs Getem as a
//                             local server for the Getem tab; Getem stops when that browser closes
//    /start                   started by the Start menu entry "Getem": Getem in its own window
//    /pick-folder <folder>    started by Getem itself: shows the Windows folder dialog and writes
//                             the chosen folder (UTF-8) to standard output
//  Getem brings its own Python (python\pythonw.exe in the Getem folder), so nothing is installed
//  on first use. Everything is logged to <Getem folder>\.cache\host-log.txt.
//  Language level: C# 5 (compiled with the compiler built into Windows).
// =====================================================================
using System;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;

namespace Icewolf.GetemHost
{
    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            string mode = args.Length > 0 ? args[0].ToLowerInvariant() : "";
            try
            {
                if (mode == "/pick-folder")
                    return FolderPicker.Run(args.Length > 1 ? args[1] : null);
                if (mode == "/start")
                {
                    string error = Launcher.Run(false, null);
                    Launcher.Log(error == null ? "window version started" : "ERROR " + error);
                    if (error != null)
                        MessageBox.Show(error, "Getem", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return error == null ? 0 : 1;
                }
                if (mode == "/serve")
                {
                    // optional 2nd argument: the browser's process number - Getem stops when it closes
                    uint pid;
                    string browserPid = args.Length > 1 && uint.TryParse(args[1], out pid) && pid > 0 ? pid.ToString() : null;
                    string error = Launcher.Run(true, browserPid);
                    Launcher.Log(error == null ? "OK" : "ERROR " + error);
                    return error == null ? 0 : 1;
                }
                return 2;   // unknown request: do nothing
            }
            catch (Exception ex)
            {
                Launcher.Log("ERROR " + ex.GetType().Name + ": " + ex.Message);
                return 1;
            }
        }
    }

    internal static class Launcher
    {
        /// <summary>Starts Getem (server for the tab, or its own window). Returns null on success, otherwise an error text.</summary>
        public static string Run(bool server, string browserPid)
        {
            string dir = GetemDir();
            if (dir == null) return "Getem is not installed. Please reinstall Icewolf (Getem Edition).";
            WaitForUpdate(dir);

            string pythonw = Path.Combine(dir, "python", "pythonw.exe");
            if (!File.Exists(pythonw))
                return "Getem's Python is missing (" + pythonw + "). Please reinstall Icewolf (Getem Edition).";
            if (!File.Exists(Path.Combine(dir, "getem", "web", "index.html")))
                return "Getem's interface is missing. Please reinstall Icewolf (Getem Edition).";

            // Getem asks this helper for the folder dialog (it has no window toolkit of its own).
            Environment.SetEnvironmentVariable("ICEWOLF_GETEM_HOST", System.Reflection.Assembly.GetExecutingAssembly().Location);

            if (server)
            {
                if (!File.Exists(Path.Combine(dir, "icewolf_server.py")))
                    return "This Getem version has no tab mode. Please reinstall Icewolf (Getem Edition).";
                string watch = browserPid != null ? " --browser-pid " + browserPid : "";   // digits only (parsed above)
                Log("starting Getem for the browser tab (" + dir + ")");
                return StartProcess(pythonw, "\"" + Path.Combine(dir, "icewolf_server.py") + "\"" + watch, dir);
            }
            Log("starting Getem in its own window (" + dir + ")");
            return StartProcess(pythonw, "-m getem.app", dir);
        }

        /// <summary>Appends a line to getem\.cache\host-log.txt (read by the browser on errors).</summary>
        public static void Log(string msg)
        {
            try
            {
                string dir = GetemDir();
                if (dir == null) return;
                string cache = Path.Combine(dir, ".cache");
                Directory.CreateDirectory(cache);
                string f = Path.Combine(cache, "host-log.txt");
                if (File.Exists(f) && new FileInfo(f).Length > 64 * 1024) File.Delete(f);
                File.AppendAllText(f, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "  " + msg + "\r\n");
            }
            catch { }
        }

        private const string UpdateLock = ".icewolf-updating";   // same name as Getem.UpdateLockName in IcewolfSetup.cs

        /// <summary>Portable: ..\getem next to the helper folder. Installed: %LOCALAPPDATA%\Icewolf\Getem
        /// (also while Icewolf.exe is unpacking it for this user).</summary>
        private static string GetemDir()
        {
            string hostDir = Path.GetDirectoryName(System.Reflection.Assembly.GetExecutingAssembly().Location);
            string portable = Path.GetFullPath(Path.Combine(hostDir, "..", "getem"));
            if (File.Exists(Path.Combine(portable, "getem", "app.py"))) return portable;
            string installed = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Icewolf", "Getem");
            if (File.Exists(Path.Combine(installed, "getem", "app.py")) || File.Exists(Path.Combine(installed, UpdateLock)))
                return installed;
            return null;
        }

        /// <summary>
        /// Icewolf.exe keeps the update lock open while it unpacks a new Getem for this user (the first
        /// start after installing or updating Icewolf). Waits up to 3 minutes for it. A lock that can be
        /// deleted is a leftover of an interrupted update.
        /// </summary>
        private static void WaitForUpdate(string dir)
        {
            string lockFile = Path.Combine(dir, UpdateLock);
            for (int i = 0; i < 180 && File.Exists(lockFile); i++)
            {
                try { File.Delete(lockFile); Log("removed a leftover update lock"); return; }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
                if (i == 0) Log("Getem is being unpacked by Icewolf - waiting");
                System.Threading.Thread.Sleep(1000);
            }
        }

        // ---------------------------------------------------------------- CreateProcess
        // The browser runs this helper inside a job object that is closed when the helper
        // exits. CREATE_BREAKAWAY_FROM_JOB lets Getem keep running after that.
        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct STARTUPINFO
        {
            public int cb;
            public string lpReserved, lpDesktop, lpTitle;
            public int dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars, dwFillAttribute, dwFlags;
            public short wShowWindow, cbReserved2;
            public IntPtr lpReserved2, hStdInput, hStdOutput, hStdError;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct PROCESS_INFORMATION
        {
            public IntPtr hProcess, hThread;
            public int dwProcessId, dwThreadId;
        }

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode, EntryPoint = "CreateProcessW")]
        private static extern bool CreateProcess(string application, StringBuilder commandLine, IntPtr processAttributes,
            IntPtr threadAttributes, bool inheritHandles, uint creationFlags, IntPtr environment, string currentDirectory,
            ref STARTUPINFO startupInfo, out PROCESS_INFORMATION processInformation);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool CloseHandle(IntPtr handle);

        private const uint DETACHED_PROCESS = 0x00000008;
        private const uint CREATE_BREAKAWAY_FROM_JOB = 0x01000000;

        private static string StartProcess(string exe, string args, string dir)
        {
            if (TryCreate(exe, args, dir, DETACHED_PROCESS | CREATE_BREAKAWAY_FROM_JOB)) return null;
            if (TryCreate(exe, args, dir, DETACHED_PROCESS)) return null;      // job does not allow breakaway
            return "Could not start Getem (error " + Marshal.GetLastWin32Error() + ").";
        }

        private static bool TryCreate(string exe, string args, string dir, uint flags)
        {
            var si = new STARTUPINFO();
            si.cb = Marshal.SizeOf(typeof(STARTUPINFO));
            PROCESS_INFORMATION pi;
            var cmd = new StringBuilder("\"" + exe + "\" " + args);
            // inheritHandles = false: Getem never gets access to the browser's handles
            if (!CreateProcess(exe, cmd, IntPtr.Zero, IntPtr.Zero, false, flags, IntPtr.Zero, dir, ref si, out pi))
                return false;
            CloseHandle(pi.hThread);
            CloseHandle(pi.hProcess);
            return true;
        }
    }

    // -------------------------------------------------------------------- folder dialog
    /// <summary>The modern Windows folder dialog (IFileOpenDialog with FOS_PICKFOLDERS), always on top.</summary>
    internal static class FolderPicker
    {
        public static int Run(string initial)
        {
            string picked = null;
            using (var owner = new Form())
            {
                // An invisible, always-on-top owner: the dialog appears in front of the browser.
                owner.ShowInTaskbar = false;
                owner.FormBorderStyle = FormBorderStyle.None;
                owner.StartPosition = FormStartPosition.CenterScreen;
                owner.Size = new Size(1, 1);
                owner.Opacity = 0;
                owner.TopMost = true;
                owner.Text = "Getem";
                owner.Show();
                owner.Activate();
                try { picked = Pick(owner.Handle, initial); }
                catch (Exception ex) { Launcher.Log("folder dialog: " + ex.Message); }
            }
            if (string.IsNullOrEmpty(picked)) return 1;
            byte[] data = new UTF8Encoding(false).GetBytes(picked);
            using (Stream stdout = Console.OpenStandardOutput())
                stdout.Write(data, 0, data.Length);
            return 0;
        }

        private static string Pick(IntPtr owner, string initial)
        {
            var dialog = (IFileDialog)new FileOpenDialogCoClass();
            try
            {
                uint options;
                dialog.GetOptions(out options);
                dialog.SetOptions(options | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST | FOS_NOCHANGEDIR);
                dialog.SetTitle("Getem - choose the download folder");
                if (!string.IsNullOrEmpty(initial) && Directory.Exists(initial))
                {
                    IShellItem folder;
                    Guid iid = typeof(IShellItem).GUID;
                    if (SHCreateItemFromParsingName(initial, IntPtr.Zero, ref iid, out folder) == 0 && folder != null)
                        dialog.SetFolder(folder);
                }
                if (dialog.Show(owner) != 0) return null;      // cancelled (or failed)
                IShellItem result;
                dialog.GetResult(out result);
                IntPtr name;
                result.GetDisplayName(SIGDN_FILESYSPATH, out name);
                try { return Marshal.PtrToStringUni(name); }
                finally { Marshal.FreeCoTaskMem(name); }
            }
            finally { Marshal.ReleaseComObject(dialog); }
        }

        private const uint FOS_NOCHANGEDIR = 0x8, FOS_PICKFOLDERS = 0x20, FOS_FORCEFILESYSTEM = 0x40, FOS_PATHMUSTEXIST = 0x800;
        private const uint SIGDN_FILESYSPATH = 0x80058000;

        [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
        private static extern int SHCreateItemFromParsingName(string path, IntPtr bindContext, ref Guid riid, out IShellItem item);

        [ComImport, Guid("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7")]
        private class FileOpenDialogCoClass { }

        // IModalWindow::Show + IFileDialog, in vtable order (only up to GetResult is needed).
        [ComImport, Guid("42F85136-DB7E-439C-85F1-E4075D135FC8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        private interface IFileDialog
        {
            [PreserveSig] int Show(IntPtr parent);
            void SetFileTypes(uint count, IntPtr filters);
            void SetFileTypeIndex(uint index);
            void GetFileTypeIndex(out uint index);
            void Advise(IntPtr events, out uint cookie);
            void Unadvise(uint cookie);
            void SetOptions(uint options);
            void GetOptions(out uint options);
            void SetDefaultFolder(IShellItem item);
            void SetFolder(IShellItem item);
            void GetFolder(out IShellItem item);
            void GetCurrentSelection(out IShellItem item);
            void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string name);
            void GetFileName(out IntPtr name);
            void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string title);
            void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string text);
            void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string label);
            void GetResult(out IShellItem item);
        }

        [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        private interface IShellItem
        {
            void BindToHandler(IntPtr bindContext, ref Guid handler, ref Guid riid, out IntPtr result);
            void GetParent(out IShellItem parent);
            void GetDisplayName(uint form, out IntPtr name);
            void GetAttributes(uint mask, out uint attributes);
            void Compare(IShellItem other, uint hint, out int order);
        }
    }
}
