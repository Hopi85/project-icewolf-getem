// =====================================================================
//  Icewolf Setup / Uninstaller / Updater
//  Compiled with the C# compiler that ships with Windows (.NET Framework 4.x),
//  so building needs no extra software. Language level: C# 5.
//
//  Icewolf = LibreWolf browser engine (signed by its publisher) + Icewolf layer
//  (logo, frost theme, debloat, locked privacy settings).
//
//  IcewolfSetup.exe       this program + embedded LibreWolf package + Icewolf config
//  Icewolf-Uninstall.exe  this program without payload            (uninstall mode)
//  Icewolf-Updater.exe    same small program, started with /update (silent updater)
// =====================================================================
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using Microsoft.Win32.SafeHandles;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Effects;
using System.Windows.Media.Imaging;
using Microsoft.Win32;

namespace Icewolf.Setup
{
    // ------------------------------------------------------------------ entry point
    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
#if PORTABLE
            return Portable.Run(args);
#elif LAUNCHER
            return UserLauncher.Run(args);
#else
            // Silent background updater (started by the scheduled task, runs as SYSTEM)
            string exeName = Path.GetFileNameWithoutExtension(Assembly.GetExecutingAssembly().Location);
            if (HasArg(args, "/update") ||
                (string.Equals(exeName, "Icewolf-Updater", StringComparison.OrdinalIgnoreCase) && !HasArg(args, "/uninstall")))
                return Updater.Run();

            try
            {
                bool hasPayload = Res.Has("engine.zip");
                bool uninstall = HasArg(args, "/uninstall") || !hasPayload;

                // The uninstaller first copies itself to a private temp folder and
                // runs from there, so the whole install folder can be removed.
                if (uninstall && !HasArg(args, "/stage2"))
                {
                    Engine.RelaunchFromPrivateTemp();
                    return 0;
                }

                if (!uninstall)
                {
                    if (!Environment.Is64BitOperatingSystem || Environment.OSVersion.Version.Major < 10)
                    {
                        MessageBox.Show("Icewolf requires 64-bit Windows 10 or Windows 11.",
                                        "Icewolf", MessageBoxButton.OK, MessageBoxImage.Error);
                        return 1;
                    }
                }

                bool created;
                using (var mutex = new Mutex(true, @"Global\IcewolfSetupRunning", out created))
                {
                    if (!created)
                    {
                        MessageBox.Show("Icewolf Setup is already running.",
                                        "Icewolf", MessageBoxButton.OK, MessageBoxImage.Information);
                        return 1;
                    }
                    var app = new Application();
                    app.ShutdownMode = ShutdownMode.OnMainWindowClose;
                    int rc = app.Run(new SetupWindow(uninstall));
                    mutex.ReleaseMutex();
                    return rc;
                }
            }
            catch (Exception ex)
            {
                MessageBox.Show("Icewolf Setup:\n\n" + ex.Message, "Icewolf", MessageBoxButton.OK, MessageBoxImage.Error);
                return 1;
            }
#endif
        }

        internal static bool HasArg(string[] args, string name)
        {
            foreach (string a in args)
                if (string.Equals(a, name, StringComparison.OrdinalIgnoreCase)) return true;
            return false;
        }
    }

    internal sealed class SetupException : Exception
    {
        public SetupException(string message) : base(message) { }
    }

    // ------------------------------------------------------------------ embedded resources
    internal static class Res
    {
        public static Stream Open(string name)
        {
            return Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
        }

        public static bool Has(string name)
        {
            using (Stream s = Open(name)) { return s != null; }
        }

        public static void Extract(string name, string path)
        {
            using (Stream s = Open(name))
            {
                if (s == null) throw new SetupException("Missing embedded file: " + name);
                using (var f = new FileStream(path, FileMode.Create, FileAccess.Write, FileShare.None))
                    s.CopyTo(f);
            }
        }

        public static string Text(string name)
        {
            using (Stream s = Open(name))
            {
                if (s == null) throw new SetupException("Missing embedded file: " + name);
                using (var r = new StreamReader(s, Encoding.UTF8)) return r.ReadToEnd();
            }
        }

        public static BitmapSource Image(string name)
        {
            using (Stream s = Open(name))
            {
                if (s == null) return null;
                var bi = new BitmapImage();
                bi.BeginInit();
                bi.CacheOption = BitmapCacheOption.OnLoad;
                bi.StreamSource = s;
                bi.EndInit();
                bi.Freeze();
                return bi;
            }
        }
    }

    // ------------------------------------------------------------------ paths & constants
    internal static class Paths
    {
        public const string UninstallKey = @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Icewolf";
        public const string TaskbarId = "Icewolf.Browser";
        public const string UpdateTaskName = "Icewolf Updater";
        public const string OverridesMarker = "// Icewolf overrides";

        public static string InstallDir
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Icewolf"); }
        }
        public static string EngineDir      { get { return Path.Combine(InstallDir, "engine"); } }
        public static string BrowserExe     { get { return Path.Combine(EngineDir, Rebrand.BrandedExeName); } }
        public static string IconFile       { get { return Path.Combine(InstallDir, "icewolf.ico"); } }
        public static string Uninstaller    { get { return Path.Combine(InstallDir, "Icewolf-Uninstall.exe"); } }
        public static string UpdaterExe     { get { return Path.Combine(InstallDir, "Icewolf-Updater.exe"); } }
        public static string PolicyAddons   { get { return Path.Combine(InstallDir, "icewolf-policies.json"); } }
        public static string UpdateLog      { get { return Path.Combine(InstallDir, "update-log.txt"); } }
        public static string UpdateStatus   { get { return Path.Combine(InstallDir, Updater.StatusName); } }
        public static string UpdateLock     { get { return Path.Combine(InstallDir, "updater.lock"); } }
        /// <summary>Unelevated per-user launcher (Start menu / desktop / taskbar shortcuts point here).</summary>
        public static string LauncherExe    { get { return Path.Combine(InstallDir, "Icewolf.exe"); } }

        // Shortcuts for every user of the PC (the folders are writable by administrators only)
        public static string CommonStartMenuLnk
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonPrograms), "Icewolf.lnk"); }
        }
        public static string CommonDesktopLnk
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonDesktopDirectory), "Icewolf.lnk"); }
        }
        public static string CommonGetemLnk
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonPrograms), "Getem.lnk"); }
        }

        // Getem integration
        // Native messaging registration of Icewolf versions before 1.3 - only removed, never written.
        public const string LegacyNativeHostsKey = @"SOFTWARE\Mozilla\NativeMessagingHosts\icewolf_getem";
        public static string GetemDir
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Icewolf", "Getem"); }
        }
        public static string GetemHostDir   { get { return Path.Combine(InstallDir, "getem-host"); } }
        /// <summary>Getem's program package (getem.zip + its version), written by the setup (admin-only folder).
        /// Each user's Icewolf.exe unpacks it into that user's GetemDir. Not named "getem": that name means a
        /// portable Getem folder to Rebrand.InstallScripts.</summary>
        public static string GetemPackageDir { get { return Path.Combine(InstallDir, "getem-package"); } }
        public static string GetemPackage    { get { return Path.Combine(GetemPackageDir, "getem.zip"); } }
        public static string GetemPackageVersion { get { return Path.Combine(GetemPackageDir, "getem-version.txt"); } }
        public static string GetemLnk
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Getem.lnk"); }
        }

        public static string ProfileRoot
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "Icewolf"); }
        }
        public static string ProfileDir     { get { return Path.Combine(ProfileRoot, "Profile"); } }
        /// <summary>LibreWolf's user-writable overrides file. Icewolf versions up to 1.6 wrote it; it is now
        /// only cleaned up (Icewolf's locked settings live in the engine's own config file instead).</summary>
        public static string OverridesFile
        {
            get
            {
                return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
                                    ".librewolf", "librewolf.overrides.cfg");
            }
        }
        public static string StartMenuLnk
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Icewolf.lnk"); }
        }
        public static string DesktopLnk
        {
            get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Icewolf.lnk"); }
        }

        /// <summary>
        /// Creates a temp folder that only Administrators and SYSTEM can access,
        /// so nothing can swap files between verification and (elevated) use.
        /// </summary>
        public static string CreatePrivateTempDir()
        {
            string baseDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "Temp");
            var admins = new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null);
            var system = new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null);
            var me = WindowsIdentity.GetCurrent().User;

            for (int i = 0; i < 5; i++)
            {
                string dir = Path.Combine(baseDir, "Icewolf-" + Guid.NewGuid().ToString("N"));
                if (Directory.Exists(dir) || File.Exists(dir)) continue;

                var ds = new DirectorySecurity();
                ds.SetAccessRuleProtection(true, false);
                var inherit = InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit;
                ds.AddAccessRule(new FileSystemAccessRule(admins, FileSystemRights.FullControl, inherit, PropagationFlags.None, AccessControlType.Allow));
                ds.AddAccessRule(new FileSystemAccessRule(system, FileSystemRights.FullControl, inherit, PropagationFlags.None, AccessControlType.Allow));
                Directory.CreateDirectory(dir, ds);

                var owner = Directory.GetAccessControl(dir).GetOwner(typeof(SecurityIdentifier)) as SecurityIdentifier;
                if (owner != null && (owner.Equals(admins) || owner.Equals(system) || owner.Equals(me)))
                    return dir;
            }
            throw new SetupException("Could not create a private temporary folder.");
        }
    }

    // ------------------------------------------------------------------ signature checks
    internal static class Authenticode
    {
        /// <summary>
        /// Exact organisation (O=) / common name (CN=) in the code-signing certificate of LibreWolf's Windows
        /// builds, as seen on LibreWolf 161.0-1: "CN=OSSign (Scheibling Consulting AB), O=OSSign (Scheibling Consulting AB)".
        /// </summary>
        public const string LibreWolfSigner = "OSSign (Scheibling Consulting AB)";

        private static readonly Guid GenericVerifyV2 = new Guid("00AAC56B-CD44-11d0-8CC2-00C04FC295EE");

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct WINTRUST_FILE_INFO
        {
            public uint cbStruct;
            [MarshalAs(UnmanagedType.LPWStr)] public string pcwszFilePath;
            public IntPtr hFile;
            public IntPtr pgKnownSubject;
        }

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct WINTRUST_DATA
        {
            public uint cbStruct;
            public IntPtr pPolicyCallbackData;
            public IntPtr pSIPClientData;
            public uint dwUIChoice;
            public uint fdwRevocationChecks;
            public uint dwUnionChoice;
            public IntPtr pFile;
            public uint dwStateAction;
            public IntPtr hWVTStateData;
            public IntPtr pwszURLReference;
            public uint dwProvFlags;
            public uint dwUIContext;
            public IntPtr pSignatureSettings;
        }

        [DllImport("wintrust.dll", ExactSpelling = true, CharSet = CharSet.Unicode)]
        private static extern int WinVerifyTrust(IntPtr hwnd, [MarshalAs(UnmanagedType.LPStruct)] Guid action, IntPtr data);

        private const uint WTD_UI_NONE = 2;
        private const uint WTD_REVOKE_NONE = 0;
        private const uint WTD_CHOICE_FILE = 1;
        private const uint WTD_STATEACTION_VERIFY = 1;
        private const uint WTD_STATEACTION_CLOSE = 2;
        private const uint WTD_DISABLE_MD2_MD4 = 0x2000;

        private const uint TRUST_E_NOSIGNATURE = 0x800B0100;
        private const uint TRUST_E_SUBJECT_FORM_UNKNOWN = 0x800B0003;

        /// <summary>
        /// True if the file is intact and carries a valid signature from a trusted publisher.
        /// "unsigned" tells apart a file without any signature from one whose signature is broken.
        /// </summary>
        public static bool IsValidlySigned(string path, out string reason, out bool unsigned)
        {
            reason = "";
            unsigned = false;
            var fi = new WINTRUST_FILE_INFO();
            fi.cbStruct = (uint)Marshal.SizeOf(typeof(WINTRUST_FILE_INFO));
            fi.pcwszFilePath = path;

            IntPtr pFile = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(WINTRUST_FILE_INFO)));
            IntPtr pData = IntPtr.Zero;
            bool fileMarshaled = false;
            int hr;
            try
            {
                Marshal.StructureToPtr(fi, pFile, false);
                fileMarshaled = true;

                var wd = new WINTRUST_DATA();
                wd.cbStruct = (uint)Marshal.SizeOf(typeof(WINTRUST_DATA));
                wd.dwUIChoice = WTD_UI_NONE;
                wd.fdwRevocationChecks = WTD_REVOKE_NONE;
                wd.dwUnionChoice = WTD_CHOICE_FILE;
                wd.pFile = pFile;
                wd.dwStateAction = WTD_STATEACTION_VERIFY;
                wd.dwProvFlags = WTD_DISABLE_MD2_MD4;

                pData = Marshal.AllocHGlobal(Marshal.SizeOf(typeof(WINTRUST_DATA)));
                Marshal.StructureToPtr(wd, pData, false);

                hr = WinVerifyTrust(IntPtr.Zero, GenericVerifyV2, pData);

                wd = (WINTRUST_DATA)Marshal.PtrToStructure(pData, typeof(WINTRUST_DATA));
                wd.dwStateAction = WTD_STATEACTION_CLOSE;
                Marshal.StructureToPtr(wd, pData, false);
                WinVerifyTrust(IntPtr.Zero, GenericVerifyV2, pData);
            }
            finally
            {
                if (pData != IntPtr.Zero) Marshal.FreeHGlobal(pData);
                if (fileMarshaled) Marshal.DestroyStructure(pFile, typeof(WINTRUST_FILE_INFO));
                Marshal.FreeHGlobal(pFile);
            }

            if (hr != 0)
            {
                uint code = unchecked((uint)hr);
                unsigned = code == TRUST_E_NOSIGNATURE || code == TRUST_E_SUBJECT_FORM_UNKNOWN;
                reason = unsigned ? "not signed" : "signature invalid (0x" + hr.ToString("X8") + ")";
                return false;
            }
            return true;
        }

        public static string Signer(string path)
        {
            try { return new X509Certificate2(X509Certificate.CreateFromSignedFile(path)).Subject; }
            catch { return ""; }
        }

        /// <summary>
        /// True if the certificate subject names exactly this organisation (O=...) or common name (CN=...).
        /// A plain "contains" test would also accept e.g. "O=Not Scheibling Consulting AB Ltd".
        /// </summary>
        public static bool SubjectIs(string subject, string organisation)
        {
            if (string.IsNullOrEmpty(subject)) return false;
            string esc = Regex.Escape(organisation);
            return Regex.IsMatch(subject, @"(^|,\s*)(O|CN)=(""" + esc + @"""|" + esc + @")\s*(,|$)", RegexOptions.IgnoreCase);
        }

        /// <summary>
        /// Microsoft runtime files that LibreWolf ships with Microsoft's own signature: the Visual C++ /
        /// Universal C runtime and the Windows App SDK runtime (Microsoft.*.dll, CoreMessagingXP.dll, marshal.dll).
        /// </summary>
        public static bool IsMicrosoftRuntimeName(string name)
        {
            return Regex.IsMatch(name, MicrosoftRuntimePattern, RegexOptions.IgnoreCase);
        }
        public const string MicrosoftRuntimePattern =
            @"^(msvcp\d+(_\w+)?|vcruntime\d+(_\d+)?|ucrtbase|concrt\d+|vccorlib\d+|api-ms-win-[a-z0-9-]+|microsoft\.[a-z0-9.]+|coremessagingxp|marshal)\.dll$";

        /// <summary>
        /// Program libraries that LibreWolf ships without a signature. Only these exact names may be
        /// unsigned; any other unsigned .exe/.dll stops the build/installation/update. Keep this list in
        /// sync with $UnsignedAllowed in build.ps1 (the build log lists the files if this ever changes).
        /// </summary>
        public static readonly string[] UnsignedAllowed = new string[] { };

        /// <summary>
        /// Verifies a LibreWolf package folder. Throws on failure:
        ///  - every .exe and .dll must carry a valid signature from LibreWolf's publisher;
        ///  - exceptions: Microsoft's C/C++ runtime files signed by Microsoft, and the few libraries in
        ///    UnsignedAllowed that LibreWolf ships unsigned;
        ///  - no file may have a broken (tampered) signature.
        /// This does not cover omni.ja (the browser's own program code), librewolf.cfg and other data files:
        /// they carry no Windows signature. Downloads are therefore also checked as a whole against
        /// LibreWolf's OpenPGP signature (Updater.VerifySignature; in build.ps1 for the embedded engine).
        /// </summary>
        public static void VerifyPackage(string dir)
        {
            foreach (string must in new string[] { "librewolf.exe", "xul.dll" })
                if (!File.Exists(Path.Combine(dir, must)))
                    throw new SetupException("Missing " + must + " in browser package.");

            foreach (string f in Directory.GetFiles(dir, "*.*", SearchOption.AllDirectories))
            {
                string ext = Path.GetExtension(f).ToLowerInvariant();
                if (ext != ".exe" && ext != ".dll") continue;
                string name = Path.GetFileName(f);

                string why;
                bool unsigned;
                if (IsValidlySigned(f, out why, out unsigned))
                {
                    string subject = Signer(f);
                    if (SubjectIs(subject, LibreWolfSigner)) continue;
                    if (IsMicrosoftRuntimeName(name) && SubjectIs(subject, "Microsoft Corporation")) continue;
                    throw new SetupException("Security check failed: "
                                             + name + " is not signed by LibreWolf's publisher (" + subject + ").");
                }
                if (unsigned && Array.IndexOf(UnsignedAllowed, name.ToLowerInvariant()) >= 0) continue;
                throw new SetupException("Security check failed for "
                                         + name + ": " + why);
            }
        }
    }

    // ------------------------------------------------------------------ shared engine logic
    internal static class Engine
    {
        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        private static extern bool MoveFileEx(string existingFileName, string newFileName, int flags);
        private const int MOVEFILE_DELAY_UNTIL_REBOOT = 0x4;

        public static bool BrowserRunning() { return BrowserRunning(Paths.EngineDir); }

        public static bool BrowserRunning(string engineDir)
        {
            string prefix = engineDir.TrimEnd('\\') + "\\";
            foreach (string name in new string[] { "icewolf", "librewolf" })
                foreach (Process p in Process.GetProcessesByName(name))
                {
                    try
                    {
                        if (p.MainModule.FileName.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)) return true;
                    }
                    catch { }
                    finally { p.Dispose(); }
                }
            return false;
        }

        // ---------------------------------------------------------- install
        public static void Install(bool desktopShortcut, Action<double, string> progress)
        {
            if (BrowserRunning())
                throw new SetupException("Icewolf is running. Please close it and try again.");

            StopUpdater();
            string tmp = Paths.CreatePrivateTempDir();
            try
            {
                // 1. unpack the embedded browser engine
                progress(0.04, "Unpacking browser engine...");
                string zip = Path.Combine(tmp, "engine.zip");
                Res.Extract("engine.zip", zip);
                string unpacked = Path.Combine(tmp, "x");
                SafeExtract(zip, unpacked, delegate(double f)
                {
                    progress(0.06 + 0.40 * f, "Unpacking browser engine...");
                });
                File.Delete(zip);
                string package = FindPackageRoot(unpacked);

                // 2. verify digital signatures of every program file on this PC
                progress(0.48, "Verifying digital signatures...");
                Authenticode.VerifyPackage(package);

                // 3. put the engine in place
                progress(0.62, "Installing browser engine...");
                Directory.CreateDirectory(Paths.InstallDir);
                // The new engine gets Icewolf's policies, settings and branding and is checked BEFORE it
                // replaces the installed one, so a problem can never leave a half-finished browser.
                Res.Extract("policies.json", Paths.PolicyAddons);
                MergePolicies(package, Paths.PolicyAddons);
                StageEngine(package, BuildInfo.EngineVersion, Paths.EngineDir, Paths.PolicyAddons);
                SwapEngine(Paths.EngineDir);
                TryDeleteFile(Paths.UpdateStatus);

                // 4. Icewolf layer in Program Files
                progress(0.78, "Applying privacy and security settings...");
                Res.Extract("icewolf.ico", Paths.IconFile);
                Res.Extract("Uninstaller.exe", Paths.Uninstaller);
                Res.Extract("Uninstaller.exe", Paths.UpdaterExe);
                // 5. The per-user part (profile, theme, Getem's program files) is NOT done here: this
                //    installer runs as administrator, and writing into a user's folders with admin rights
                //    can be redirected (junctions) and lands in the wrong account when another account
                //    approves the UAC prompt. Icewolf.exe (unelevated) does it for each user on start.
                Res.Extract("Launcher.exe", Paths.LauncherExe);

                Getem.UnregisterHost(RegistryHive.LocalMachine);     // from an earlier Icewolf version
                if (Getem.Bundled)
                {
                    // Getem: helper + browser button + its program package. Icewolf.exe unpacks the package
                    // for each user (unelevated) into %LOCALAPPDATA%\Icewolf\Getem.
                    progress(0.84, "Installing Getem...");
                    Directory.CreateDirectory(Paths.GetemHostDir);
                    Res.Extract("GetemHost.exe", Path.Combine(Paths.GetemHostDir, "GetemHost.exe"));
                    Directory.CreateDirectory(Paths.GetemPackageDir);
                    Res.Extract("getem.zip", Paths.GetemPackage);
                    Res.Extract("getem-version.txt", Paths.GetemPackageVersion);
                    Rebrand.InstallGetemButton(Paths.EngineDir);
                }
                else
                {
                    // Version without Getem: remove the helper of an earlier "with Getem" install
                    // (Getem data in %LOCALAPPDATA%\Icewolf\Getem is kept)
                    DeleteDir(Paths.GetemHostDir);
                    DeleteDir(Paths.GetemPackageDir);
                    TryDeleteFile(Paths.CommonGetemLnk);
                    Rebrand.InstallScripts(Paths.EngineDir);          // core script only
                }

                // 6. shortcuts for all users, with the Icewolf taskbar identity
                progress(0.88, "Creating shortcuts...");
                SetTaskbarId();
                // per-user shortcuts of Icewolf 1.6 and older (pointed at one user's profile)
                TryDeleteFile(Paths.StartMenuLnk);
                TryDeleteFile(Paths.DesktopLnk);
                TryDeleteFile(Paths.GetemLnk);
                ShellLink.Create(Paths.CommonStartMenuLnk);
                if (desktopShortcut) ShellLink.Create(Paths.CommonDesktopLnk);
                else TryDeleteFile(Paths.CommonDesktopLnk);
                if (Getem.Bundled)
                    ShellLink.CreateSimple(Paths.CommonGetemLnk, Paths.LauncherExe, "/getem",
                                           Paths.InstallDir, "Getem - video search & download",
                                           Path.Combine(Paths.GetemHostDir, "GetemHost.exe"));

                // 7. Apps entry + automatic updates
                progress(0.94, "Enabling automatic security updates...");
                using (RegistryKey hklm = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
                using (RegistryKey k = hklm.CreateSubKey(Paths.UninstallKey))
                {
                    k.SetValue("DisplayName", "Icewolf");
                    k.SetValue("DisplayVersion", BuildInfo.EngineVersion);
                    k.SetValue("EngineVersion", BuildInfo.EngineVersion);
                    k.SetValue("Publisher", "Icewolf Project");
                    k.SetValue("DisplayIcon", Paths.IconFile);
                    k.SetValue("InstallLocation", Paths.InstallDir);
                    k.SetValue("UninstallString", "\"" + Paths.Uninstaller + "\" /uninstall");
                    k.SetValue("NoModify", 1, RegistryValueKind.DWord);
                    k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                    k.SetValue("EstimatedSize", DirSizeKb(Paths.InstallDir), RegistryValueKind.DWord);
                }
                using (RegistryKey hklm = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
                    DefaultBrowser.Register(hklm, Paths.LauncherExe, Paths.IconFile);
                CreateUpdateTask(tmp);
                // First check right away: the engine inside this setup may be weeks old.
                RunHidden(SchTasks(), "/Run /TN \"" + Paths.UpdateTaskName + "\"");

                progress(1.0, "Done");
            }
            finally
            {
                DeleteDir(tmp);
            }
        }

        // ---------------------------------------------------------- uninstall
        public static void Uninstall(bool removeProfile, Action<double, string> progress)
        {
            if (BrowserRunning())
                throw new SetupException("Icewolf is running. Please close it and try again.");

            progress(0.10, "Removing automatic updates...");
            StopUpdater();
            RunHidden(SchTasks(), "/Delete /TN \"" + Paths.UpdateTaskName + "\" /F");

            progress(0.30, "Removing shortcuts...");
            TryDeleteFile(Paths.CommonStartMenuLnk);
            TryDeleteFile(Paths.CommonDesktopLnk);
            TryDeleteFile(Paths.CommonGetemLnk);
            TryDeleteFile(Paths.StartMenuLnk);       // per-user shortcuts of Icewolf 1.6 and older
            TryDeleteFile(Paths.DesktopLnk);
            RemoveTaskbarId();

            progress(0.50, "Removing files...");
            string dir = Paths.InstallDir;
            if (string.Equals(Path.GetFileName(dir), "Icewolf", StringComparison.OrdinalIgnoreCase) && dir.Length > 10)
                DeleteDir(dir);

            using (RegistryKey hklm = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
            {
                hklm.DeleteSubKeyTree(Paths.UninstallKey, false);
                DefaultBrowser.Unregister(hklm);
            }

            RemoveLegacyOverrides();
            TryDeleteFile(Paths.GetemLnk);
            Getem.UnregisterHost(RegistryHive.LocalMachine);

            if (removeProfile)
            {
                // The profile of the account that runs the uninstaller. DeleteDir never follows
                // junctions/symbolic links, so a redirected folder cannot make it delete other files.
                progress(0.85, "Removing profile...");
                string prof = Paths.ProfileRoot;
                if (string.Equals(Path.GetFileName(prof), "Icewolf", StringComparison.OrdinalIgnoreCase))
                    DeleteDir(prof);
                // Getem program + its Python environment (your downloads in "Downloads\Getem" are kept)
                DeleteDir(Paths.GetemDir);
            }
            progress(1.0, "Done");
        }

        // ---------------------------------------------------------- engine files
        /// <summary>Extracts a zip, refusing any entry that would land outside the target folder.</summary>
        public static void SafeExtract(string zipPath, string target, Action<double> onProgress)
        {
            Directory.CreateDirectory(target);
            string root = Path.GetFullPath(target).TrimEnd('\\') + "\\";
            using (ZipArchive zip = ZipFile.OpenRead(zipPath))
            {
                int total = zip.Entries.Count, n = 0;
                foreach (ZipArchiveEntry e in zip.Entries)
                {
                    n++;
                    string dest = Path.GetFullPath(Path.Combine(target, e.FullName.Replace('/', '\\')));
                    if (!dest.StartsWith(root, StringComparison.OrdinalIgnoreCase))
                        throw new SetupException("Unsafe path in browser package: " + e.FullName);
                    if (e.FullName.EndsWith("/") || e.FullName.EndsWith("\\"))
                    {
                        Directory.CreateDirectory(dest);
                        continue;
                    }
                    Directory.CreateDirectory(Path.GetDirectoryName(dest));
                    e.ExtractToFile(dest, true);
                    if (onProgress != null && (n % 25 == 0 || n == total)) onProgress((double)n / Math.Max(1, total));
                }
            }
        }

        /// <summary>Finds the folder that contains librewolf.exe inside the extracted package.</summary>
        public static string FindPackageRoot(string dir)
        {
            if (File.Exists(Path.Combine(dir, "librewolf.exe"))) return dir;
            foreach (string sub in Directory.GetDirectories(dir))
            {
                if (File.Exists(Path.Combine(sub, "librewolf.exe"))) return sub;
                foreach (string sub2 in Directory.GetDirectories(sub))
                    if (File.Exists(Path.Combine(sub2, "librewolf.exe"))) return sub2;
            }
            throw new SetupException("librewolf.exe not found in browser package.");
        }

        /// <summary>Inside every engine Icewolf prepared: its version, written last (= the folder is complete).</summary>
        public const string VersionMarker = "icewolf-engine-version.txt";

        /// <summary>A finished new engine waiting to be swapped in (next to the engine folder).</summary>
        public static string ReadyDir(string engineDir) { return engineDir + ".ready"; }

        /// <summary>Version of an engine folder that Icewolf completed, or null.</summary>
        public static string MarkedVersion(string dir)
        {
            try
            {
                string f = Path.Combine(dir, VersionMarker);
                string v = File.Exists(f) ? File.ReadAllText(f).Trim() : null;
                return Updater.IsVersion(v) && File.Exists(Path.Combine(dir, Rebrand.BrandedExeName)) ? v : null;
            }
            catch { return null; }
        }

        /// <summary>
        /// Prepares a verified package next to the installed engine: copies it (not moved, so it gets the
        /// normal Program Files permissions), adds Icewolf's settings and branding and checks the result.
        /// The installed engine is not touched, so this also works while the browser is open.
        /// </summary>
        public static void StageEngine(string package, string version, string engineDir, string addonsFile)
        {
            string ready = ReadyDir(engineDir);
            string partial = engineDir + ".new-" + Guid.NewGuid().ToString("N").Substring(0, 8);
            try
            {
                DeleteDir(ready);
                if (Directory.Exists(ready)) throw new SetupException("An older prepared update could not be removed.");
                CopyDir(package, partial);
                Rebrand.Apply(partial);
                Rebrand.VerifyApplied(partial, addonsFile);
                File.WriteAllText(Path.Combine(partial, VersionMarker), version, new UTF8Encoding(false));
                MoveDir(partial, ready);
            }
            catch
            {
                DeleteDir(partial);
                throw;
            }
        }

        /// <summary>
        /// Puts the prepared engine in place: two folder renames, a moment's work. If the second one fails,
        /// the old engine is put back. Windows refuses the rename while the browser is running.
        /// </summary>
        public static void SwapEngine(string engineDir)
        {
            string ready = ReadyDir(engineDir);
            if (MarkedVersion(ready) == null) throw new SetupException("The prepared engine is incomplete.");
            string old = engineDir + ".old-" + Guid.NewGuid().ToString("N").Substring(0, 8);
            bool hadOld = Directory.Exists(engineDir);
            if (hadOld) MoveDir(engineDir, old);
            try { MoveDir(ready, engineDir); }
            catch
            {
                if (hadOld && !Directory.Exists(engineDir)) MoveDir(old, engineDir);   // roll back
                throw;
            }
            if (hadOld) DeleteDir(old);
        }

        /// <summary>Renames a folder; retries for a few seconds, because virus scanners briefly lock new files.</summary>
        private static void MoveDir(string from, string to)
        {
            for (int attempt = 0; ; attempt++)
            {
                try { Directory.Move(from, to); return; }
                catch (Exception ex)
                {
                    if (attempt >= 9 || !(ex is IOException || ex is UnauthorizedAccessException)) throw;
                    Thread.Sleep(500);
                }
            }
        }

        /// <summary>
        /// Cleans up after an update that was cut off (power loss, crash). If the engine itself is missing,
        /// the prepared or the previous one is put back. Returns false if there is still no usable engine.
        /// </summary>
        public static bool Recover(string engineDir, Action<string> log)
        {
            string parent = Path.GetDirectoryName(engineDir), name = Path.GetFileName(engineDir);
            string exe = Path.Combine(engineDir, Rebrand.BrandedExeName);
            if (!File.Exists(exe) && !BrowserRunning(engineDir))
            {
                if (MarkedVersion(ReadyDir(engineDir)) != null)
                {
                    log("The browser engine is missing or damaged - using the prepared one.");
                    SwapEngine(engineDir);
                }
                else
                    foreach (string old in Directory.GetDirectories(parent, name + ".old-*"))
                    {
                        if (!File.Exists(Path.Combine(old, Rebrand.BrandedExeName))) continue;
                        log("The browser engine is missing or damaged - putting the previous one back.");
                        DeleteDir(engineDir);
                        MoveDir(old, engineDir);
                        break;
                    }
            }
            bool ok = File.Exists(exe);
            if (ok)
                foreach (string pattern in new string[] { name + ".old-*", name + ".new-*" })
                    foreach (string left in Directory.GetDirectories(parent, pattern)) DeleteDir(left);
            return ok;
        }

        /// <summary>
        /// Stops a running updater before the setup or uninstaller changes the same files. (It may be
        /// waiting for the browser to close; its prepared update is replaced by the setup anyway.)
        /// </summary>
        private static void StopUpdater()
        {
            RunHidden(SchTasks(), "/End /TN \"" + Paths.UpdateTaskName + "\"");
            for (int i = 0; i < 20 && File.Exists(Paths.UpdateLock); i++)
            {
                try { using (new FileStream(Paths.UpdateLock, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) return; }
                catch (IOException) { Thread.Sleep(500); }
                catch (UnauthorizedAccessException) { return; }
            }
        }

        /// <summary>Adds Icewolf's policies to LibreWolf's own policies.json (re-done after every update).</summary>
        public static void MergePolicies() { MergePolicies(Paths.EngineDir, Paths.PolicyAddons); }

        public static void MergePolicies(string engineDir, string addonsFile)
        {
            var ser = new JavaScriptSerializer();
            string dist = Path.Combine(engineDir, "distribution");
            string target = Path.Combine(dist, "policies.json");
            Directory.CreateDirectory(dist);

            Dictionary<string, object> doc = null;
            if (File.Exists(target))
            {
                // Never silently drop LibreWolf's own policies: if its file cannot be read, stop here and
                // leave it untouched (the caller logs/shows the error) instead of replacing it.
                try { doc = ser.Deserialize<Dictionary<string, object>>(File.ReadAllText(target)); }
                catch (Exception ex)
                {
                    throw new SetupException("LibreWolf's policies.json could not be read - Icewolf's policies were not added (" +
                                             ex.Message + ").");
                }
                if (doc == null) throw new SetupException("LibreWolf's policies.json is empty - Icewolf's policies were not added.");
            }
            if (doc == null) doc = new Dictionary<string, object>();
            Dictionary<string, object> policies = null;
            object existing;
            if (doc.TryGetValue("policies", out existing)) policies = existing as Dictionary<string, object>;
            if (policies == null) { policies = new Dictionary<string, object>(); doc["policies"] = policies; }

            var addons = ser.Deserialize<Dictionary<string, object>>(File.ReadAllText(addonsFile));
            var add = addons["policies"] as Dictionary<string, object>;
            if (add != null) DeepMerge(policies, add);

            File.WriteAllText(target, ser.Serialize(doc), new UTF8Encoding(false));
        }

        /// <summary>
        /// Merges Icewolf's values into LibreWolf's: nested settings are combined key by key
        /// (e.g. "SearchEngines": only "Default" is set, LibreWolf's engine list is kept).
        /// </summary>
        private static void DeepMerge(Dictionary<string, object> target, Dictionary<string, object> add)
        {
            foreach (KeyValuePair<string, object> kv in add)
            {
                object existing;
                var addDict = kv.Value as Dictionary<string, object>;
                if (addDict != null && target.TryGetValue(kv.Key, out existing) && existing is Dictionary<string, object>)
                    DeepMerge((Dictionary<string, object>)existing, addDict);
                else if (kv.Value is System.Collections.IList && target.TryGetValue(kv.Key, out existing) && existing is System.Collections.IList)
                    target[kv.Key] = MergeLists((System.Collections.IList)existing, (System.Collections.IList)kv.Value);
                else
                    target[kv.Key] = kv.Value;
            }
            // DuckDuckGo is Icewolf's search engine: it must never be on a "remove" list.
            object se;
            if (target.TryGetValue("SearchEngines", out se) && se is Dictionary<string, object>)
            {
                object rem;
                var engines = (Dictionary<string, object>)se;
                if (engines.TryGetValue("Remove", out rem) && rem is System.Collections.IList)
                {
                    var kept = new System.Collections.ArrayList();
                    foreach (object o in (System.Collections.IList)rem)
                        if (!string.Equals(o as string, "DuckDuckGo", StringComparison.OrdinalIgnoreCase)) kept.Add(o);
                    engines["Remove"] = kept;
                }
            }
        }

        /// <summary>Lists are combined: LibreWolf's entries stay, Icewolf's are added unless an
        /// entry with the same value (or the same "Name") is already there.</summary>
        private static System.Collections.ArrayList MergeLists(System.Collections.IList existing, System.Collections.IList add)
        {
            var result = new System.Collections.ArrayList(existing);
            foreach (object item in add)
            {
                bool dup = false;
                var itemDict = item as Dictionary<string, object>;
                foreach (object old in result)
                {
                    var oldDict = old as Dictionary<string, object>;
                    if (itemDict != null && oldDict != null)
                    {
                        object a, b;
                        if (itemDict.TryGetValue("Name", out a) && oldDict.TryGetValue("Name", out b) &&
                            string.Equals(a as string, b as string, StringComparison.OrdinalIgnoreCase)) { dup = true; break; }
                    }
                    else if (Equals(item, old)) { dup = true; break; }
                }
                if (!dup) result.Add(item);
            }
            return result;
        }

        /// <summary>
        /// Icewolf 1.6 and older wrote its settings to %USERPROFILE%\.librewolf\librewolf.overrides.cfg -
        /// a file that a real LibreWolf on the same PC also reads. Removes Icewolf's file (only if it is
        /// Icewolf's, recognised by its first line) and puts back the user's own file if one was saved.
        /// Never follows a junction/symbolic link.
        /// </summary>
        public static void RemoveLegacyOverrides()
        {
            try
            {
                string file = Paths.OverridesFile;
                string dir = Path.GetDirectoryName(file);
                if (!Directory.Exists(dir) || IsReparsePoint(dir)) return;
                if (File.Exists(file) && !IsReparsePoint(file) &&
                    File.ReadAllText(file).StartsWith(Paths.OverridesMarker, StringComparison.Ordinal))
                    File.Delete(file);
                string backup = file + ".before-icewolf";
                if (File.Exists(backup) && !IsReparsePoint(backup) && !File.Exists(file)) File.Move(backup, file);
            }
            catch { }
        }

        public static bool IsReparsePoint(string path)
        {
            try { return (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0; }
            catch { return false; }
        }

        // ---------------------------------------------------------- taskbar identity
        /// <summary>
        /// The browser reads its Windows taskbar ID from SOFTWARE\Mozilla\[Name]\TaskBarIDs
        /// ([Name] from the engine's application.ini, i.e. "LibreWolf"). Our shortcuts get the same ID, so Windows
        /// shows the Icewolf icon on the taskbar.
        /// </summary>
        public static void SetTaskbarId()
        {
            // Machine-wide (HKLM), so it applies to every user. Older versions also wrote the
            // installing account's HKCU; RemoveTaskbarId still cleans that up.
            foreach (string keyPath in TaskbarKeyPaths())
                using (RegistryKey root = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
                using (RegistryKey k = root.CreateSubKey(keyPath))
                {
                    RemoveOurValues(k);
                    k.SetValue(Paths.EngineDir, Paths.TaskbarId, RegistryValueKind.String);
                }
        }

        private static void RemoveTaskbarId()
        {
            foreach (string keyPath in TaskbarKeyPaths())
                foreach (RegistryKey root in TaskbarRoots())
                {
                    try
                    {
                        using (root)
                        using (RegistryKey k = root.OpenSubKey(keyPath, true))
                            if (k != null) RemoveOurValues(k);
                    }
                    catch { }
                }
        }

        public static List<string> TaskbarKeyPaths() { return TaskbarKeyPaths(Paths.EngineDir); }

        public static List<string> TaskbarKeyPaths(string engineDir)
        {
            string vendor = "", name = "LibreWolf";
            try
            {
                string ini = Path.Combine(engineDir, "application.ini");
                if (File.Exists(ini))
                {
                    bool inApp = false;
                    foreach (string raw in File.ReadAllLines(ini))
                    {
                        string line = raw.Trim();
                        if (line.StartsWith("[")) { inApp = string.Equals(line, "[App]", StringComparison.OrdinalIgnoreCase); continue; }
                        if (!inApp) continue;
                        if (line.StartsWith("Vendor=", StringComparison.OrdinalIgnoreCase)) vendor = line.Substring(7).Trim();
                        else if (line.StartsWith("Name=", StringComparison.OrdinalIgnoreCase)) name = line.Substring(5).Trim();
                    }
                }
            }
            catch { }

            var list = new List<string>();
            if (Regex.IsMatch(name, @"^[A-Za-z0-9 ._-]{1,64}$"))
            {
                // The engine always looks under "Mozilla\<Name>" (inherited from Firefox),
                // e.g. SOFTWARE\Mozilla\LibreWolf\TaskBarIDs - this is the one that matters.
                list.Add(@"SOFTWARE\Mozilla\" + name + @"\TaskBarIDs");
                if (vendor.Length > 0 && Regex.IsMatch(vendor, @"^[A-Za-z0-9 ._-]{1,64}$"))
                    list.Add(@"SOFTWARE\" + vendor + @"\" + name + @"\TaskBarIDs");
                list.Add(@"SOFTWARE\" + name + @"\TaskBarIDs");
            }
            return list;
        }

        private static RegistryKey[] TaskbarRoots()
        {
            return new RegistryKey[]
            {
                RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64),
                RegistryKey.OpenBaseKey(RegistryHive.CurrentUser, RegistryView.Registry64)
            };
        }

        private static void RemoveOurValues(RegistryKey k)
        {
            foreach (string name in k.GetValueNames())
                if (string.Equals(name.TrimEnd('\\'), Paths.EngineDir, StringComparison.OrdinalIgnoreCase))
                    k.DeleteValue(name, false);
        }

        // ---------------------------------------------------------- automatic updates
        private static string SchTasks()
        {
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "schtasks.exe");
        }

        /// <summary>
        /// Administrators and SYSTEM: full control. The signed-in user: read and start only, for the browser's
        /// "Check for updates" button. The task always runs the same program with the same argument and
        /// verifies everything itself, so being able to start it gives no further rights.
        /// </summary>
        internal const string TaskRights = "D:(A;;FA;;;BA)(A;;FA;;;SY)(A;;GRGX;;;IU)";

        /// <summary>
        /// Scheduled task: runs the updater as SYSTEM at boot, shortly after login and every 4 hours. At boot a
        /// prepared update is installed before anyone can open the browser. The updater may wait up to
        /// 3 h 45 min for the browser to close, hence the 5 hour limit; a second start is ignored meanwhile.
        /// </summary>
        private static void CreateUpdateTask(string tmp)
        {
            string start = DateTime.Now.AddMinutes(10).ToString("yyyy-MM-ddTHH:mm:ss", CultureInfo.InvariantCulture);
            string xml =
                "<?xml version=\"1.0\" encoding=\"UTF-16\"?>\r\n" +
                "<Task version=\"1.2\" xmlns=\"http://schemas.microsoft.com/windows/2004/02/mit/task\">\r\n" +
                "  <RegistrationInfo><Description>Keeps the Icewolf browser engine up to date with security fixes.</Description>" +
                "<SecurityDescriptor>" + TaskRights + "</SecurityDescriptor></RegistrationInfo>\r\n" +
                "  <Triggers>\r\n" +
                "    <BootTrigger><Enabled>true</Enabled></BootTrigger>\r\n" +
                "    <LogonTrigger><Enabled>true</Enabled><Delay>PT1M</Delay></LogonTrigger>\r\n" +
                "    <TimeTrigger><StartBoundary>" + start + "</StartBoundary><Enabled>true</Enabled>\r\n" +
                "      <Repetition><Interval>PT4H</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition></TimeTrigger>\r\n" +
                "  </Triggers>\r\n" +
                "  <Principals><Principal id=\"Author\"><UserId>S-1-5-18</UserId><RunLevel>HighestAvailable</RunLevel></Principal></Principals>\r\n" +
                "  <Settings>\r\n" +
                "    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\r\n" +
                "    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\r\n" +
                "    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\r\n" +
                "    <StartWhenAvailable>true</StartWhenAvailable>\r\n" +
                "    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>\r\n" +
                "    <ExecutionTimeLimit>PT5H</ExecutionTimeLimit>\r\n" +
                "    <Priority>7</Priority>\r\n" +
                "  </Settings>\r\n" +
                "  <Actions Context=\"Author\"><Exec><Command>" + System.Security.SecurityElement.Escape(Paths.UpdaterExe) +
                "</Command><Arguments>/update</Arguments></Exec></Actions>\r\n" +
                "</Task>\r\n";
            string xmlFile = Path.Combine(tmp, "task.xml");
            File.WriteAllText(xmlFile, xml, Encoding.Unicode);
            // Windows keeps the old permissions when a task is overwritten (/F), so the task of an earlier
            // version is deleted first. Otherwise the "Check for updates" button would not be allowed to start it.
            RunHidden(SchTasks(), "/Delete /TN \"" + Paths.UpdateTaskName + "\" /F");
            int code = RunHidden(SchTasks(), "/Create /TN \"" + Paths.UpdateTaskName + "\" /XML \"" + xmlFile + "\" /F");
            if (code != 0)
                throw new SetupException(string.Format("Automatic updates could not be enabled (code {0}).", code));
        }

        // ---------------------------------------------------------- launch / self handling
        /// <summary>Starts Icewolf as the normal (non-admin) user via Explorer - never elevated.</summary>
        public static void LaunchUnelevated()
        {
            try
            {
                if (!File.Exists(Paths.CommonStartMenuLnk)) return;
                string explorer = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "explorer.exe");
                var psi = new ProcessStartInfo(explorer, "\"" + Paths.CommonStartMenuLnk + "\"");
                psi.UseShellExecute = false;
                Process.Start(psi).Dispose();
            }
            catch { }
        }

        public static void RelaunchFromPrivateTemp()
        {
            string self = Assembly.GetExecutingAssembly().Location;
            string tmp = Paths.CreatePrivateTempDir();
            string copy = Path.Combine(tmp, "Icewolf-Uninstall.exe");
            File.Copy(self, copy, true);
            var psi = new ProcessStartInfo(copy, "/uninstall /stage2");
            psi.UseShellExecute = false;
            psi.WorkingDirectory = tmp;
            Process.Start(psi).Dispose();
        }

        public static void ScheduleSelfDelete()
        {
            try
            {
                string self = Assembly.GetExecutingAssembly().Location;
                string dir = Path.GetDirectoryName(self);
                MoveFileEx(self, null, MOVEFILE_DELAY_UNTIL_REBOOT);
                if (Path.GetFileName(dir).StartsWith("Icewolf-", StringComparison.OrdinalIgnoreCase))
                    MoveFileEx(dir, null, MOVEFILE_DELAY_UNTIL_REBOOT);
            }
            catch { }
        }

        // ---------------------------------------------------------- helpers
        /// <summary>
        /// "-profile <dir>" plus the caller's arguments (e.g. a URL or file to open). Launcher switches
        /// ("/...") and arguments containing quotes are dropped; every argument is quoted by the Windows
        /// rules, so a trailing backslash can no longer swallow the closing quote and merge arguments.
        /// </summary>
        public static string BrowserCommandLine(string profile, string[] args)
        {
            var sb = new StringBuilder("-profile ").Append(QuoteArg(profile));
            foreach (string a in args)
            {
                if (string.IsNullOrEmpty(a) || a.StartsWith("/", StringComparison.Ordinal)) continue;
                if (a.IndexOf('"') >= 0) continue;
                sb.Append(' ').Append(QuoteArg(a));
            }
            return sb.ToString();
        }

        /// <summary>Quotes one argument for CommandLineToArgvW (no embedded quotes expected).</summary>
        public static string QuoteArg(string a)
        {
            int trailing = 0;
            while (trailing < a.Length && a[a.Length - 1 - trailing] == '\\') trailing++;
            return "\"" + a + new string('\\', trailing) + "\"";
        }

        public static int RunHidden(string exe, string args)
        {
            var psi = new ProcessStartInfo(exe, args);
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            using (Process p = Process.Start(psi))
            {
                p.WaitForExit();
                return p.ExitCode;
            }
        }

        public static void CopyDirPublic(string src, string dst) { CopyDir(src, dst); }

        private static void CopyDir(string src, string dst)
        {
            Directory.CreateDirectory(dst);
            foreach (string f in Directory.GetFiles(src))
                File.Copy(f, Path.Combine(dst, Path.GetFileName(f)), true);
            foreach (string d in Directory.GetDirectories(src))
                CopyDir(d, Path.Combine(dst, Path.GetFileName(d)));
        }

        private static int DirSizeKb(string dir)
        {
            try
            {
                long total = 0;
                foreach (string f in Directory.GetFiles(dir, "*", SearchOption.AllDirectories))
                    total += new FileInfo(f).Length;
                return (int)Math.Min(int.MaxValue, total / 1024);
            }
            catch { return 0; }
        }

        public static void TryDeleteFile(string path)
        {
            try { if (File.Exists(path)) File.Delete(path); } catch { }
        }

        /// <summary>
        /// Deletes a folder tree. Junctions and symbolic links are removed as links - never followed -
        /// so a redirected folder can never make Icewolf (possibly running as administrator) touch
        /// files outside the folder.
        /// </summary>
        public static void DeleteDir(string dir)
        {
            for (int attempt = 0; attempt < 10; attempt++)
            {
                try
                {
                    if (!Directory.Exists(dir)) return;
                    DeleteTree(new DirectoryInfo(dir));
                    return;
                }
                catch { Thread.Sleep(500); }
            }
        }

        private static void DeleteTree(DirectoryInfo dir)
        {
            if ((dir.Attributes & FileAttributes.ReparsePoint) != 0) { dir.Delete(false); return; }   // the link only
            foreach (FileInfo f in dir.GetFiles())
            {
                if ((f.Attributes & FileAttributes.ReparsePoint) == 0 && (f.Attributes & FileAttributes.ReadOnly) != 0)
                    f.Attributes = FileAttributes.Normal;
                f.Delete();                                       // a symbolic link: deletes the link
            }
            foreach (DirectoryInfo d in dir.GetDirectories()) DeleteTree(d);
            dir.Delete(false);
        }
    }

    // ------------------------------------------------------------------ silent background updater
    /// <summary>
    /// Runs as SYSTEM from the scheduled task. Checks LibreWolf's official release feed, downloads a newer
    /// engine package, verifies it (checksum, LibreWolf's OpenPGP signature over the whole package, version,
    /// Windows signatures) and prepares it completely next to the installed one - also while the browser is
    /// open. It is swapped in as soon as the browser is closed. The state is written to update-status.json;
    /// the browser reads it and tells the user when an update is waiting or updates keep failing.
    /// </summary>
    internal static class Updater
    {
        private const string ReleaseApi = "https://librewolf.dev/api/v1/repos/librewolf/bsys6/releases/latest";
        private const string DownloadBase = "https://dl.librewolf.net/librewolf/";

        public static int Run()
        {
            // "Only one updater at a time" is a lock file in the install folder that only SYSTEM and
            // administrators can open. (A named Global\ mutex could be created first by any user,
            // which would have stopped all updates without a trace.)
            FileStream lockFile = OpenLock();
            if (lockFile == null) { Log("Another update is running - skipped."); return 0; }
            using (lockFile)
            {
                try { return Check(); }
                catch (Exception ex)
                {
                    Log("ERROR: " + ex.Message);
                    return 1;
                }
            }
        }

        private static FileStream OpenLock()
        {
            if (!Directory.Exists(Paths.InstallDir)) return null;
            var fs = new FileSecurity();
            fs.SetAccessRuleProtection(true, false);
            fs.AddAccessRule(new FileSystemAccessRule(new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null),
                                                      FileSystemRights.FullControl, AccessControlType.Allow));
            fs.AddAccessRule(new FileSystemAccessRule(new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null),
                                                      FileSystemRights.FullControl, AccessControlType.Allow));
            try
            {
                var stream = new FileStream(Paths.UpdateLock, FileMode.OpenOrCreate, FileSystemRights.FullControl,
                                            FileShare.None, 16, FileOptions.None, fs);
                stream.SetAccessControl(fs);                      // also tightens a file left by an older version
                return stream;
            }
            catch (IOException) { return null; }                 // held by a running updater
        }

        private static int Check()
        {
            if (!File.Exists(Paths.PolicyAddons)) { Log("Icewolf is not installed - nothing to do."); return 0; }
            try
            {
                RunUpdate(Paths.EngineDir, Paths.PolicyAddons, InstalledVersion, LatestVersionWithRetry,
                          Paths.CreatePrivateTempDir, SetInstalledVersion, TimeSpan.FromMinutes(225), Log);
                return 0;
            }
            catch (Exception ex)
            {
                WriteStatus(Paths.EngineDir, null, null, ex.Message);
                throw;
            }
        }

        /// <summary>One complete update run. Everything outside the engine folder is passed in, so it can be tested.</summary>
        internal static void RunUpdate(string engineDir, string addonsFile, Func<string> installedVersion, Func<string> latestVersion,
                                       Func<string> tempDir, Action<string> setInstalled, TimeSpan maxWait, Action<string> log)
        {
            bool usable = Engine.Recover(engineDir, log);
            string installed = usable ? (Engine.MarkedVersion(engineDir) ?? installedVersion()) : "0";
            if (!usable) log("The browser engine is missing - downloading it again.");

            // 1. An update prepared earlier: install it first (works without a network, e.g. at boot).
            string ready = Engine.MarkedVersion(Engine.ReadyDir(engineDir));
            if (ready != null && CompareVersions(ready, installed) <= 0) { Engine.DeleteDir(Engine.ReadyDir(engineDir)); ready = null; }
            if (ready != null && !Engine.BrowserRunning(engineDir)) { InstallReady(engineDir, ready, setInstalled, log); installed = ready; ready = null; }

            // 2. Anything newer? Prepare it, whether or not the browser is open.
            string latest = latestVersion();
            if (CompareVersions(latest, installed) <= 0)
            {
                log("Up to date (" + installed + ").");
                WriteStatus(engineDir, "", latest, "");
                return;
            }
            if (ready == null || CompareVersions(latest, ready) > 0)
            {
                log("Preparing update " + installed + " -> " + latest);
                WriteStatus(engineDir, null, null, null, latest);
                string tmp = tempDir();
                try { DownloadVerifyPrepare(latest, engineDir, addonsFile, tmp, log); }
                finally { Engine.DeleteDir(tmp); }
                ready = latest;
            }
            WriteStatus(engineDir, ready, latest, "");

            // 3. Swap it in once the browser is closed.
            if (Engine.BrowserRunning(engineDir)) log("Update " + ready + " is ready - it is installed when Icewolf is closed.");
            DateTime until = DateTime.UtcNow + maxWait;
            while (Engine.BrowserRunning(engineDir))
            {
                if (DateTime.UtcNow > until) { log("Icewolf is still open - trying again at the next check."); return; }
                Thread.Sleep(2000);
            }
            InstallReady(engineDir, ready, setInstalled, log);
        }

        private static void InstallReady(string engineDir, string version, Action<string> setInstalled, Action<string> log)
        {
            Engine.SwapEngine(engineDir);
            setInstalled(version);
            WriteStatus(engineDir, "", version, "");
            log("Update to " + version + " installed and verified.");
        }

        private static void SetInstalledVersion(string version)
        {
            using (RegistryKey hklm = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
            using (RegistryKey k = hklm.OpenSubKey(Paths.UninstallKey, true))
            {
                if (k == null) return;
                k.SetValue("EngineVersion", version);
                k.SetValue("DisplayVersion", version);
            }
        }

        // ---------------------------------------------------------- status for the browser
        public const string StatusName = "update-status.json";

        /// <summary>
        /// ready: version waiting to be installed ("" = none, null = leave as it is); checkedVersion: set after a
        /// successful check; error: "" = none, null = leave as it is. Contains no information about the user.
        /// </summary>
        internal static void WriteStatus(string engineDir, string ready, string checkedVersion, string error, string preparing = "")
        {
            try
            {
                string file = Path.Combine(Path.GetDirectoryName(engineDir), StatusName);
                var ser = new JavaScriptSerializer();
                Dictionary<string, object> d = null;
                try { if (File.Exists(file)) d = ser.Deserialize<Dictionary<string, object>>(File.ReadAllText(file)); } catch { }
                if (d == null) d = new Dictionary<string, object>();
                string now = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ", CultureInfo.InvariantCulture);
                if (ready != null)
                {
                    object before;
                    d.TryGetValue("ready", out before);
                    if (ready.Length == 0) d["readySince"] = "";
                    else if (string.IsNullOrEmpty(before as string)) d["readySince"] = now;   // a newer one replacing it keeps the date
                    d["ready"] = ready;
                }
                if (checkedVersion != null) d["lastCheck"] = now;
                d["lastTry"] = now;
                d["preparing"] = preparing;            // version being downloaded right now
                if (error == "") d["failingSince"] = "";
                else if (error != null)
                {
                    object since;
                    if (!d.TryGetValue("failingSince", out since) || string.IsNullOrEmpty(since as string)) d["failingSince"] = now;
                }
                if (error != null) d["error"] = error;
                File.WriteAllText(file, ser.Serialize(d), new UTF8Encoding(false));
            }
            catch { }
        }

        // ---------------------------------------------------------- download + verification
        /// <summary>
        /// Downloads LibreWolf's portable build of the given version, verifies it and prepares it as the next
        /// engine (Engine.ReadyDir). Throws if anything is not right; the installed engine is never touched.
        /// </summary>
        public static void DownloadVerifyPrepare(string version, string engineDir, string addonsFile, string tmp, Action<string> log)
        {
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
            string url = DownloadBase + version + "/librewolf-" + version + "-windows-x86_64-portable.zip";
            string zip = Path.Combine(tmp, "engine.zip");
            string sumFile = Path.Combine(tmp, "engine.sha256");
            string sigFile = Path.Combine(tmp, "engine.sig");
            Download(url + ".sig", sigFile);
            Download(url + ".sha256sum", sumFile);
            Download(url, zip);
            VerifyAndPrepare(version, zip, sumFile, sigFile, FreshSigningKey(log), engineDir, addonsFile, tmp, log);
        }

        internal static void VerifyAndPrepare(string version, string zip, string sumFile, string sigFile, string freshKey,
                                              string engineDir, string addonsFile, string tmp, Action<string> log)
        {
            // 1. checksum: catches damaged downloads (it comes from the same server, so it proves nothing more)
            string expected = File.ReadAllText(sumFile).Trim().Split(new char[] { ' ', '\t' }, 2)[0].ToLowerInvariant();
            if (!Regex.IsMatch(expected, "^[0-9a-f]{64}$")) throw new SetupException("Invalid checksum file.");
            string actual;
            using (var sha = SHA256.Create())
            using (var fs = File.OpenRead(zip))
                actual = BitConverter.ToString(sha.ComputeHash(fs)).Replace("-", "").ToLowerInvariant();
            if (actual != expected) throw new SetupException("Checksum mismatch - download rejected.");

            // 2. LibreWolf's signature over the whole package, including omni.ja and librewolf.cfg
            string signer = OpenPgp.VerifyDetached(zip, File.ReadAllBytes(sigFile), OpenPgp.LibreWolfPrimaryKey,
                                                   new string[] { Res.Text("librewolf-signing-key.asc"), freshKey });
            log("LibreWolf's signature is valid (key " + signer + ").");

            string unpacked = Path.Combine(tmp, "x");
            Engine.SafeExtract(zip, unpacked, null);
            Engine.TryDeleteFile(zip);
            string package = Engine.FindPackageRoot(unpacked);

            // 3. the version that was announced? (an old package with known holes is genuinely signed, too)
            string inside = PackageVersion(package);
            if (inside != version.Split('-')[0])
                throw new SetupException("The download contains version " + inside + " instead of " + version + " - rejected.");

            // 4. Windows signatures of every program file, then prepare the new engine
            Authenticode.VerifyPackage(package);
            Engine.MergePolicies(package, addonsFile);
            Engine.StageEngine(package, version, engineDir, addonsFile);
        }

        private static string PackageVersion(string package)
        {
            bool inApp = false;
            foreach (string raw in File.ReadAllLines(Path.Combine(package, "application.ini")))
            {
                string line = raw.Trim();
                if (line.StartsWith("[", StringComparison.Ordinal)) inApp = line == "[App]";
                else if (inApp && line.StartsWith("Version=", StringComparison.Ordinal)) return line.Substring(8).Trim();
            }
            return "(unknown)";
        }

        /// <summary>
        /// LibreWolf's current public key from a public key server: brings new subkeys (LibreWolf replaces them
        /// from time to time) and revocations. The server is not trusted: OpenPgp accepts only what the pinned
        /// primary key has signed. Without an answer, the built-in copy is used.
        /// </summary>
        private static string FreshSigningKey(Action<string> log)
        {
            try
            {
                using (var wc = NewClient())
                {
                    string key = wc.DownloadString("https://keys.openpgp.org/vks/v1/by-fingerprint/" + OpenPgp.LibreWolfPrimaryKey);
                    if (key.IndexOf("BEGIN PGP PUBLIC KEY BLOCK", StringComparison.Ordinal) >= 0) return key;
                }
            }
            catch (Exception ex) { log("Note: LibreWolf's key could not be refreshed (" + ex.Message + ") - using the built-in copy."); }
            return null;
        }

        private static string InstalledVersion()
        {
            using (RegistryKey hklm = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
            using (RegistryKey k = hklm.OpenSubKey(Paths.UninstallKey))
            {
                string v = k == null ? null : k.GetValue("EngineVersion") as string;
                return string.IsNullOrEmpty(v) ? "0" : v;
            }
        }

        public static string LatestVersion()
        {
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
            string json;
            using (var wc = NewClient()) json = wc.DownloadString(ReleaseApi);
            var doc = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(json);
            object tag;
            if (!doc.TryGetValue("tag_name", out tag) || !(tag is string)) throw new SetupException("Release feed has no version.");
            string v = (string)tag;
            if (!IsVersion(v)) throw new SetupException("Unexpected version format: " + v);
            return v;
        }

        public static bool IsVersion(string v) { return v != null && Regex.IsMatch(v, @"^\d{1,4}(\.\d{1,4}){0,3}-\d{1,3}$"); }

        /// <summary>Right after boot or login the network is often not up yet: tries for about 3 minutes.</summary>
        private static string LatestVersionWithRetry()
        {
            for (int attempt = 0; ; attempt++)
            {
                try { return LatestVersion(); }
                catch (WebException) { if (attempt >= 6) throw; }
                Thread.Sleep(30000);
            }
        }

        /// <summary>Compares versions like "161.0.1-2" numerically. Returns &gt;0 if a is newer.</summary>
        public static int CompareVersions(string a, string b)
        {
            int[] x = Parts(a), y = Parts(b);
            for (int i = 0; i < Math.Max(x.Length, y.Length); i++)
            {
                int p = i < x.Length ? x[i] : 0, q = i < y.Length ? y[i] : 0;
                if (p != q) return p.CompareTo(q);
            }
            return 0;
        }

        private static int[] Parts(string v)
        {
            var list = new List<int>();
            string[] main = v.Split('-');
            foreach (string s in main[0].Split('.')) { int n; list.Add(int.TryParse(s, out n) ? n : 0); }
            while (list.Count < 4) list.Add(0);
            int rel = 0;
            if (main.Length > 1) int.TryParse(main[1], out rel);
            list.Add(rel);
            return list.ToArray();
        }

        /// <summary>WebClient without its endless waiting: gives up when a server stops answering.</summary>
        private sealed class TimedClient : WebClient
        {
            protected override WebRequest GetWebRequest(Uri address)
            {
                WebRequest r = base.GetWebRequest(address);
                r.Timeout = 60000;
                var http = r as HttpWebRequest;
                if (http != null) http.ReadWriteTimeout = 60000;
                return r;
            }
        }

        private static WebClient NewClient()
        {
            var wc = new TimedClient();
            wc.Headers[HttpRequestHeader.UserAgent] = "Icewolf-Updater";
            return wc;
        }

        private static void Download(string url, string path)
        {
            using (var wc = NewClient()) wc.DownloadFile(url, path);
        }

        private static void Log(string msg)
        {
            try
            {
                string log = Paths.UpdateLog;
                if (File.Exists(log) && new FileInfo(log).Length > 256 * 1024) File.Delete(log);
                File.AppendAllText(log, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture) + "  " + msg + "\r\n");
            }
            catch { }
        }
    }

    // ------------------------------------------------------------------ program icon
    /// <summary>
    /// Creates engine\icewolf.exe: a copy of the verified librewolf.exe whose embedded program
    /// icons are replaced with the Icewolf logo. Windows takes the taskbar, window and Alt+Tab
    /// icon from the program file, so this shows the Icewolf logo everywhere.
    /// librewolf.exe itself stays untouched (and signed).
    /// </summary>
    internal static class Rebrand
    {
        public const string BrandedExeName = "icewolf.exe";

        private const uint LOAD_LIBRARY_AS_DATAFILE = 0x2;
        private const uint LOAD_LIBRARY_AS_IMAGE_RESOURCE = 0x20;
        private static readonly IntPtr RT_ICON = new IntPtr(3);
        private static readonly IntPtr RT_GROUP_ICON = new IntPtr(14);
        private const ushort IconIdBase = 31000;

        private delegate bool EnumResNameProc(IntPtr hModule, IntPtr lpType, IntPtr lpName, IntPtr lParam);
        private delegate bool EnumResLangProc(IntPtr hModule, IntPtr lpType, IntPtr lpName, ushort wLanguage, IntPtr lParam);

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode, EntryPoint = "LoadLibraryExW")]
        private static extern IntPtr LoadLibraryEx(string fileName, IntPtr hFile, uint flags);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool FreeLibrary(IntPtr hModule);
        [DllImport("kernel32.dll", SetLastError = true, EntryPoint = "EnumResourceNamesW")]
        private static extern bool EnumResourceNames(IntPtr hModule, IntPtr lpType, EnumResNameProc proc, IntPtr lParam);
        [DllImport("kernel32.dll", SetLastError = true, EntryPoint = "EnumResourceLanguagesW")]
        private static extern bool EnumResourceLanguages(IntPtr hModule, IntPtr lpType, IntPtr lpName, EnumResLangProc proc, IntPtr lParam);
        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode, EntryPoint = "BeginUpdateResourceW")]
        private static extern IntPtr BeginUpdateResource(string fileName, bool deleteExisting);
        [DllImport("kernel32.dll", SetLastError = true, EntryPoint = "UpdateResourceW")]
        private static extern bool UpdateResource(IntPtr hUpdate, IntPtr lpType, IntPtr lpName, ushort language, byte[] data, uint size);
        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode, EntryPoint = "UpdateResourceW")]
        private static extern bool UpdateResourceNamed(IntPtr hUpdate, IntPtr lpType, string lpName, ushort language, byte[] data, uint size);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool EndUpdateResource(IntPtr hUpdate, bool discard);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr FindResourceEx(IntPtr hModule, IntPtr lpType, IntPtr lpName, ushort language);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr LoadResource(IntPtr hModule, IntPtr hResInfo);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr LockResource(IntPtr hResData);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern uint SizeofResource(IntPtr hModule, IntPtr hResInfo);
        private static readonly IntPtr RT_VERSION = new IntPtr(16);

        [DllImport("imagehlp.dll", SetLastError = true)]
        private static extern bool ImageEnumerateCertificates(SafeFileHandle file, ushort typeFilter, out uint count, IntPtr indices, uint indexCount);
        [DllImport("imagehlp.dll", SetLastError = true)]
        private static extern bool ImageRemoveCertificate(SafeFileHandle file, uint index);

        private sealed class Group
        {
            public int Id;          // used when Name == null
            public string Name;
            public ushort Language;
            public byte[] Data;     // resource contents (only loaded when requested)
        }

        public static void CreateBrandedExe(string engineDir)
        {
            string src = Path.Combine(engineDir, "librewolf.exe");
            string dst = Path.Combine(engineDir, BrandedExeName);
            string tmp = dst + ".tmp";
            Engine.TryDeleteFile(tmp);
            File.Copy(src, tmp, true);
            try
            {
                byte[] ico;
                using (Stream s = Res.Open("icewolf.ico"))
                using (var ms = new MemoryStream())
                {
                    if (s == null) throw new SetupException("Missing embedded icon.");
                    s.CopyTo(ms);
                    ico = ms.ToArray();
                }
                StripSignature(tmp);    // the copy is modified, so its (now invalid) signature is removed
                List<Group> groups = ListResources(src, RT_GROUP_ICON, false);
                if (groups.Count == 0) groups.Add(new Group { Id = 1, Language = 0 });
                List<Group> versions = ListResources(src, RT_VERSION, true);
                ReplaceIcons(tmp, ico, groups, versions);
                Log("icewolf.exe: OK (" + groups.Count + " icon groups, " + versions.Count + " version blocks replaced)");
            }
            catch (Exception ex)
            {
                // Never leave Icewolf without a working program: fall back to a plain copy.
                Log("icewolf.exe: FAILED - " + ex.GetType().Name + ": " + ex.Message + " -> using plain copy (LibreWolf logo/name)");
                Engine.TryDeleteFile(tmp);
                File.Copy(src, tmp, true);
            }
            Engine.TryDeleteFile(dst);
            File.Move(tmp, dst);
        }

        /// <summary>
        /// Replaces "LibreWolf" (any case) with "Icewolf" in a UTF-16 version resource. The new
        /// name is padded with two NUL characters, so every length field in the structure stays valid.
        /// </summary>
        private static byte[] RenameInUtf16(byte[] data)
        {
            byte[] r = (byte[])data.Clone();
            const string from = "librewolf";
            for (int i = 0; i + from.Length * 2 <= r.Length; i += 2)
            {
                bool match = true;
                for (int c = 0; c < from.Length && match; c++)
                {
                    char ch = (char)(r[i + c * 2] | (r[i + c * 2 + 1] << 8));
                    if (char.ToLowerInvariant(ch) != from[c]) match = false;
                }
                if (!match) continue;
                bool upper = r[i] == (byte)'L';
                string to = (upper ? "Icewolf" : "icewolf") + "\0\0";
                for (int c = 0; c < to.Length; c++)
                {
                    r[i + c * 2] = (byte)to[c];
                    r[i + c * 2 + 1] = 0;
                }
                i += from.Length * 2 - 2;
            }
            return r;
        }

        /// <summary>
        /// Rebrands the browser's own interface inside the engine's resource archives
        /// (engine\omni.ja and engine\browser\omni.ja):
        ///  - branding texts: "LibreWolf" -> "Icewolf" (window title, About, Settings, prompts)
        ///  - branding images: every logo/icon/wordmark replaced with the Icewolf logo
        /// On any problem the original archive is kept.
        /// </summary>
        public static bool BrandInterface(string engineDir)
        {
            bool any = false;
            foreach (string omni in new string[] { Path.Combine(engineDir, "browser", "omni.ja"), Path.Combine(engineDir, "omni.ja") })
                if (File.Exists(omni) && BrandArchive(omni)) any = true;
            return any;
        }

        private static bool BrandArchive(string omni)
        {
            string tmp = omni + ".icewolf-tmp";
            Engine.TryDeleteFile(tmp);
            bool changed = false;
            int texts = 0, images = 0, entries = 0;
            try
            {
                BitmapSource logo = Res.Image("logo512.png");
                byte[] logoSvg = ResBytes("logo.svg");
                byte[] wordSvg = ResBytes("wordmark.svg");
                byte[] ico = ResBytes("icewolf.ico");

                using (ZipArchive src = ZipFile.OpenRead(omni))
                using (ZipArchive dst = ZipFile.Open(tmp, ZipArchiveMode.Create))
                {
                    foreach (ZipArchiveEntry e in src.Entries)
                    {
                        entries++;
                        ZipArchiveEntry ne = dst.CreateEntry(e.FullName, CompressionLevel.Optimal);
                        try { ne.LastWriteTime = e.LastWriteTime; } catch { }
                        using (Stream input = e.Open())
                        using (Stream output = ne.Open())
                        {
                            byte[] replacement = null;
                            if (IsBrandFile(e.FullName))
                            {
                                string text;
                                using (var reader = new StreamReader(input, new UTF8Encoding(false))) text = reader.ReadToEnd();
                                string renamed = text.Replace("LibreWolf", "Icewolf").Replace("Librewolf", "Icewolf");
                                replacement = new UTF8Encoding(false).GetBytes(renamed);
                                if (renamed != text) { changed = true; texts++; }
                            }
                            else if (IsBrandImage(e.FullName))
                            {
                                byte[] original = ReadAll(input);
                                replacement = ReplaceImage(e.FullName, original, logo, logoSvg, wordSvg, ico);
                                if (replacement != original) { changed = true; images++; }
                            }

                            if (replacement != null) output.Write(replacement, 0, replacement.Length);
                            else input.CopyTo(output);
                        }
                    }
                }
                Log(Path.GetFileName(Path.GetDirectoryName(omni)) + "\\omni.ja: " + entries + " entries, " + texts + " texts and " + images + " images rebranded");
                if (!changed) { Engine.TryDeleteFile(tmp); return false; }
                string backup = omni + ".original";
                Engine.TryDeleteFile(backup);
                File.Move(omni, backup);
                File.Move(tmp, omni);
                Engine.TryDeleteFile(backup);
                return true;
            }
            catch (Exception ex)
            {
                Log(omni + ": FAILED - " + ex.GetType().Name + ": " + ex.Message + " (original kept)");
                Engine.TryDeleteFile(tmp);
                if (!File.Exists(omni) && File.Exists(omni + ".original")) File.Move(omni + ".original", omni);
                return false;
            }
        }

        /// <summary>Logo/icon images of the engine's branding (any "branding" folder, or a file named after LibreWolf).</summary>
        private static bool IsBrandImage(string entry)
        {
            string n = entry.Replace('\\', '/').ToLowerInvariant();
            if (!(n.EndsWith(".png") || n.EndsWith(".svg") || n.EndsWith(".ico"))) return false;
            bool brandingFolder = n.IndexOf("/branding/", StringComparison.Ordinal) >= 0 || n.StartsWith("branding/", StringComparison.Ordinal);
            string file = n.Substring(n.LastIndexOf('/') + 1);
            return brandingFolder || file.IndexOf("librewolf", StringComparison.Ordinal) >= 0;
        }

        private static byte[] ReplaceImage(string entry, byte[] original, BitmapSource logo, byte[] logoSvg, byte[] wordSvg, byte[] ico)
        {
            try
            {
                string n = entry.ToLowerInvariant();
                if (n.EndsWith(".ico")) return ico ?? original;
                if (n.EndsWith(".svg"))
                {
                    bool wide = n.IndexOf("wordmark", StringComparison.Ordinal) >= 0 || n.IndexOf("text", StringComparison.Ordinal) >= 0;
                    return (wide ? wordSvg : logoSvg) ?? original;
                }
                // PNG: render the Icewolf logo at exactly the original pixel size
                if (logo == null || original.Length < 24 || original[0] != 0x89 || original[1] != 0x50) return original;
                int w = (original[16] << 24) | (original[17] << 16) | (original[18] << 8) | original[19];
                int h = (original[20] << 24) | (original[21] << 16) | (original[22] << 8) | original[23];
                if (w <= 0 || h <= 0 || w > 4096 || h > 4096) return original;
                return RenderLogo(logo, w, h);
            }
            catch { return original; }
        }

        private static byte[] RenderLogo(BitmapSource logo, int w, int h)
        {
            var dv = new DrawingVisual();
            RenderOptions.SetBitmapScalingMode(dv, BitmapScalingMode.HighQuality);
            using (DrawingContext dc = dv.RenderOpen())
            {
                double size = Math.Min(w, h);
                dc.DrawImage(logo, new Rect((w - size) / 2, (h - size) / 2, size, size));
            }
            var rtb = new RenderTargetBitmap(w, h, 96, 96, PixelFormats.Pbgra32);
            rtb.Render(dv);
            var enc = new PngBitmapEncoder();
            enc.Frames.Add(BitmapFrame.Create(rtb));
            using (var ms = new MemoryStream())
            {
                enc.Save(ms);
                return ms.ToArray();
            }
        }

        private static byte[] ResBytes(string name)
        {
            using (Stream s = Res.Open(name))
            {
                if (s == null) return null;
                return ReadAll(s);
            }
        }

        private static byte[] ReadAll(Stream s)
        {
            using (var ms = new MemoryStream())
            {
                s.CopyTo(ms);
                return ms.ToArray();
            }
        }

        private static bool IsBrandFile(string entry)
        {
            string n = entry.Replace('\\', '/').ToLowerInvariant();
            if (n.IndexOf("/branding/", StringComparison.Ordinal) < 0 && !n.StartsWith("branding/", StringComparison.Ordinal)) return false;
            return n.EndsWith("brand.ftl") || n.EndsWith("brand.properties") || n.EndsWith("brand.dtd");
        }

        /// <summary>Program icon + program name + interface name, in one step.</summary>
        private static string logFile;

        /// <summary>Writes to branding-log.txt next to the engine folder (for troubleshooting).</summary>
        public static void Log(string msg)
        {
            try
            {
                if (logFile == null) return;
                if (File.Exists(logFile) && new FileInfo(logFile).Length > 256 * 1024) File.Delete(logFile);
                File.AppendAllText(logFile, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture) + "  " + msg + "\r\n");
            }
            catch { }
        }

        public static void SetLog(string engineDir)
        {
            logFile = Path.Combine(Path.GetDirectoryName(engineDir.TrimEnd('\\')), "branding-log.txt");
        }

        public static void Apply(string engineDir)
        {
            SetLog(engineDir);
            Log("---- branding " + engineDir);
            CreateBrandedExe(engineDir);
            BrandInterface(engineDir);
            // Carries Icewolf's locked settings: a failure here must stop the setup/update, not just be logged.
            try { InstallScripts(engineDir); }
            catch (Exception ex) { Log("Browser scripts: FAILED - " + ex.Message); throw; }
        }

        /// <summary>
        /// Makes sure an engine really has Icewolf's locked settings and policies before it is used.
        /// </summary>
        public static void VerifyApplied(string engineDir, string addonsFile)
        {
            if (!File.Exists(Path.Combine(engineDir, BrandedExeName))) throw new SetupException("icewolf.exe was not created.");

            string cfg = Path.Combine(engineDir, "librewolf.cfg");
            if (!File.Exists(cfg)) throw new SetupException("LibreWolf's settings file (librewolf.cfg) is missing - its layout has changed.");
            string text = File.ReadAllText(cfg);
            int a = text.IndexOf("/* ICEWOLF-BEGIN */", StringComparison.Ordinal), b = text.IndexOf("/* ICEWOLF-END */", StringComparison.Ordinal);
            foreach (string res in new string[] { "defaults.cfg", "librewolf.overrides.cfg" })
                if (a < 0 || b < a || text.IndexOf(Res.Text(res).Replace("\r\n", "\n"), a, b - a, StringComparison.Ordinal) < 0)
                    throw new SetupException("Icewolf's settings (" + res + ") are missing from the new engine.");

            var ser = new JavaScriptSerializer();
            var have = ser.Deserialize<Dictionary<string, object>>(File.ReadAllText(Path.Combine(engineDir, "distribution", "policies.json")))["policies"] as Dictionary<string, object>;
            var want = ser.Deserialize<Dictionary<string, object>>(File.ReadAllText(addonsFile))["policies"] as Dictionary<string, object>;
            foreach (string key in want.Keys)
                if (have == null || !have.ContainsKey(key)) throw new SetupException("Icewolf's policy \"" + key + "\" is missing from the new engine.");
        }

        /// <summary>
        /// Built-in Getem menu entry (main menu): a small script loaded by the browser's own
        /// configuration mechanism (autoconfig). No extension and no relaxed security
        /// checks are needed. Only installed when the Getem helper exists.
        /// </summary>
        public static void InstallGetemButton(string engineDir) { InstallScripts(engineDir); }

        /// <summary>
        /// Icewolf's browser scripts (autoconfig): always the core script (no engine pin prompts),
        /// plus the Getem script that matches this version (menu entry, or tab + one-click button).
        /// </summary>
        public static void InstallScripts(string engineDir)
        {
            string root = Path.GetDirectoryName(engineDir.TrimEnd('\\'));
            string getemScript = null;
            if (File.Exists(Path.Combine(root, "getem-host", "GetemHost.exe")))
            {
                // Tab + one-click button: portable (getem\server.py next to the engine) and installed
                // (Getem lives in the user's AppData, so there is no getem folder here). Only an old
                // portable Getem folder without tab support keeps the plain menu entry.
                string localGetem = Path.Combine(root, "getem");
                getemScript = !Directory.Exists(localGetem) || File.Exists(Path.Combine(localGetem, "server.py"))
                    ? "getem-tab.js" : "getem-button.js";
            }
            Log("Browser scripts: core" + (getemScript != null ? " + " + getemScript : " (no Getem in this version)"));

            // 1. Icewolf's locked settings, written into the engine's own config file (Program Files for
            //    the installed version). They used to go to %USERPROFILE%\.librewolf\librewolf.overrides.cfg,
            //    which (a) a real LibreWolf on the same PC also reads, (b) the portable engine never read,
            //    and (c) any program of the user could change.
            // 2. LibreWolf loads that user-writable overrides file through "autoadmin.global_config_url".
            //    Icewolf's config runs without the autoconfig sandbox (needed for its toolbar scripts), and
            //    the overrides file would run the same way - i.e. any program of the user could inject
            //    privileged code into the browser. So Icewolf switches that file off (locked).
            string settings =
                "// ---- Icewolf: no user-writable overrides file (it would run with full browser rights)\n" +
                "lockPref(\"autoadmin.global_config_url\", \"\");\n" +
                Res.Text("defaults.cfg") + "\n" + Res.Text("librewolf.overrides.cfg");     // locks last: they win
            string js = settings + "\n" + Res.Text("icewolf-core.js");
            if (getemScript != null) js += "\n" + Res.Text(getemScript);
            js = "/* ICEWOLF-BEGIN */\n" + js.Replace("\r\n", "\n") + "\n/* ICEWOLF-END */";
            string prefDir = Path.Combine(engineDir, "defaults", "pref");
            var utf8 = new UTF8Encoding(false);

            // LibreWolf loads its own librewolf.cfg (newer builds point to it from their built-in
            // settings). That file must stay the browser's config file: LibreWolf only allows its
            // built-in search engine list (and other data) when it is loaded. So Icewolf's scripts
            // are added to the end of librewolf.cfg, and nothing redirects the browser elsewhere.
            string lwCfg = Path.Combine(engineDir, "librewolf.cfg");
            if (File.Exists(lwCfg))
            {
                // Icewolf's scripts (Getem button and menu, no pin prompts, DuckDuckGo) need the config
                // file to run unrestricted, as it did before. Release builds restrict it by default, so
                // this small file only switches that off - it does NOT change which file is loaded.
                Directory.CreateDirectory(prefDir);
                File.WriteAllText(Path.Combine(prefDir, "icewolf-autoconfig.js"),
                    "// Icewolf: LibreWolf's librewolf.cfg also carries Icewolf's browser scripts,\n" +
                    "// which need the config file to run unrestricted (the file name stays LibreWolf's).\n" +
                    "pref(\"general.config.sandbox_enabled\", false);\n", utf8);
                string oldCfg = Path.Combine(engineDir, "icewolf.cfg");
                if (File.Exists(oldCfg)) File.Delete(oldCfg);
                string lwText = File.ReadAllText(lwCfg);
                if (lwText.IndexOf(js, StringComparison.Ordinal) >= 0) { Log("Browser scripts: up to date (librewolf.cfg)"); return; }
                File.WriteAllText(lwCfg, RemoveButtonBlock(lwText).TrimEnd() + "\n\n" + js + "\n", utf8);
                Log("Browser scripts: added to the end of librewolf.cfg");
                return;
            }

            // Does the engine already use an autoconfig file? Then add the button to it.
            if (Directory.Exists(prefDir))
            {
                foreach (string f in Directory.GetFiles(prefDir, "*.js"))
                {
                    if (string.Equals(Path.GetFileName(f), "icewolf-autoconfig.js", StringComparison.OrdinalIgnoreCase)) continue;
                    string prefs = File.ReadAllText(f);
                    Match m = Regex.Match(prefs, "pref\\(\\s*\"general\\.config\\.filename\"\\s*,\\s*\"([A-Za-z0-9._-]+)\"");
                    if (!m.Success) continue;
                    // only plain-text, unsandboxed config files can carry the button
                    if (Regex.IsMatch(prefs, "general\\.config\\.obscure_value\"\\s*,\\s*[1-9]")) { Log("Browser scripts: skipped (engine config is obfuscated)"); return; }
                    if (Regex.IsMatch(prefs, "general\\.config\\.sandbox_enabled\"\\s*,\\s*true")) { Log("Browser scripts: skipped (engine config runs sandboxed)"); return; }
                    string cfg = Path.Combine(engineDir, m.Groups[1].Value);
                    if (!File.Exists(cfg)) { Log("Browser scripts: skipped (" + m.Groups[1].Value + " missing)"); return; }
                    string current = File.ReadAllText(cfg);
                    if (current.IndexOf(js, StringComparison.Ordinal) >= 0) { Log("Browser scripts: up to date (" + m.Groups[1].Value + ")"); return; }
                    string text = RemoveButtonBlock(current);
                    File.WriteAllText(cfg, text.TrimEnd() + "\n\n" + js + "\n", utf8);
                    Log("Browser scripts: added to engine config " + m.Groups[1].Value);
                    return;
                }
            }

            Directory.CreateDirectory(prefDir);
            File.WriteAllText(Path.Combine(prefDir, "icewolf-autoconfig.js"),
                "// Icewolf: loads icewolf.cfg (Icewolf browser scripts)\n" +
                "pref(\"general.config.filename\", \"icewolf.cfg\");\n" +
                "pref(\"general.config.obscure_value\", 0);\n" +
                "pref(\"general.config.sandbox_enabled\", false);\n", utf8);
            string own = "// Icewolf configuration - the first line is ignored by the browser\n" + js + "\n";
            string ownPath = Path.Combine(engineDir, "icewolf.cfg");
            if (File.Exists(ownPath) && File.ReadAllText(ownPath) == own) { Log("Browser scripts: up to date (icewolf.cfg)"); return; }
            File.WriteAllText(ownPath, own, utf8);
            Log("Browser scripts: OK (icewolf.cfg)");
        }

        private static string RemoveButtonBlock(string text)
        {
            foreach (string[] m in new string[][] {
                new string[] { "/* ICEWOLF-BEGIN */", "/* ICEWOLF-END */" },
                new string[] { "/* ICEWOLF-GETEM-BEGIN", "/* ICEWOLF-GETEM-END */" } })
            {
                int a = text.IndexOf(m[0], StringComparison.Ordinal);
                int b = text.IndexOf(m[1], StringComparison.Ordinal);
                if (a >= 0 && b > a) text = text.Substring(0, a) + text.Substring(b + m[1].Length);
            }
            return text;
        }

        private static void StripSignature(string path)
        {
            using (var fs = new FileStream(path, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
            {
                uint count;
                if (!ImageEnumerateCertificates(fs.SafeFileHandle, 0xFF, out count, IntPtr.Zero, 0)) return;
                for (uint i = 0; i < count; i++) ImageRemoveCertificate(fs.SafeFileHandle, 0);
            }
        }

        private static List<Group> ListResources(string exe, IntPtr resType, bool loadData)
        {
            var result = new List<Group>();
            IntPtr module = LoadLibraryEx(exe, IntPtr.Zero, LOAD_LIBRARY_AS_DATAFILE | LOAD_LIBRARY_AS_IMAGE_RESOURCE);
            if (module == IntPtr.Zero) return result;
            try
            {
                EnumResNameProc onName = delegate(IntPtr h, IntPtr type, IntPtr name, IntPtr lp)
                {
                    bool isId = ((long)name >> 16) == 0;
                    int id = isId ? (int)(long)name : 0;
                    string str = isId ? null : Marshal.PtrToStringUni(name);
                    EnumResLangProc onLang = delegate(IntPtr h2, IntPtr t2, IntPtr n2, ushort lang, IntPtr lp2)
                    {
                        var g = new Group { Id = id, Name = str, Language = lang };
                        if (loadData)
                        {
                            IntPtr info = FindResourceEx(h2, t2, n2, lang);
                            if (info == IntPtr.Zero) return true;
                            uint size = SizeofResource(h2, info);
                            IntPtr ptr = LockResource(LoadResource(h2, info));
                            if (ptr == IntPtr.Zero || size == 0 || size > 1024 * 1024) return true;
                            g.Data = new byte[size];
                            Marshal.Copy(ptr, g.Data, 0, (int)size);
                        }
                        result.Add(g);
                        return true;
                    };
                    EnumResourceLanguages(h, type, name, onLang, IntPtr.Zero);
                    GC.KeepAlive(onLang);
                    return true;
                };
                EnumResourceNames(module, resType, onName, IntPtr.Zero);
                GC.KeepAlive(onName);
            }
            finally { FreeLibrary(module); }
            return result;
        }

        private static void ReplaceIcons(string exe, byte[] ico, List<Group> groups, List<Group> versions)
        {
            if (ico.Length < 6 || BitConverter.ToUInt16(ico, 2) != 1) throw new SetupException("Invalid icon file.");
            int count = BitConverter.ToUInt16(ico, 4);
            if (count == 0 || count > 64 || ico.Length < 6 + 16 * count) throw new SetupException("Invalid icon file.");

            var images = new List<byte[]>();
            var group = new MemoryStream();
            var w = new BinaryWriter(group);
            w.Write((ushort)0); w.Write((ushort)1); w.Write((ushort)count);
            for (int i = 0; i < count; i++)
            {
                int o = 6 + 16 * i;
                uint size = BitConverter.ToUInt32(ico, o + 8);
                uint offset = BitConverter.ToUInt32(ico, o + 12);
                if ((long)offset + size > ico.Length) throw new SetupException("Invalid icon file.");
                var img = new byte[size];
                Buffer.BlockCopy(ico, (int)offset, img, 0, (int)size);
                images.Add(img);
                w.Write(ico, o, 12);                    // width, height, colors, reserved, planes, bit count, size
                w.Write((ushort)(IconIdBase + i));      // resource id instead of file offset
            }
            w.Flush();
            byte[] groupData = group.ToArray();

            var languages = new List<ushort>();
            foreach (Group g in groups) if (!languages.Contains(g.Language)) languages.Add(g.Language);

            IntPtr h = BeginUpdateResource(exe, false);
            if (h == IntPtr.Zero) throw new SetupException("BeginUpdateResource failed: " + Marshal.GetLastWin32Error());
            bool ok = false;
            try
            {
                foreach (ushort lang in languages)
                    for (int i = 0; i < images.Count; i++)
                        if (!UpdateResource(h, RT_ICON, new IntPtr(IconIdBase + i), lang, images[i], (uint)images[i].Length))
                            throw new SetupException("UpdateResource (icon) failed: " + Marshal.GetLastWin32Error());

                foreach (Group g in groups)
                {
                    bool done = g.Name == null
                        ? UpdateResource(h, RT_GROUP_ICON, new IntPtr(g.Id), g.Language, groupData, (uint)groupData.Length)
                        : UpdateResourceNamed(h, RT_GROUP_ICON, g.Name, g.Language, groupData, (uint)groupData.Length);
                    if (!done) throw new SetupException("UpdateResource (group) failed: " + Marshal.GetLastWin32Error());
                }
                // Program name shown by Windows (permission prompts, Task Manager, file properties)
                foreach (Group v in versions)
                {
                    if (v.Data == null) continue;
                    byte[] data = RenameInUtf16(v.Data);
                    bool done = v.Name == null
                        ? UpdateResource(h, RT_VERSION, new IntPtr(v.Id), v.Language, data, (uint)data.Length)
                        : UpdateResourceNamed(h, RT_VERSION, v.Name, v.Language, data, (uint)data.Length);
                    if (!done) throw new SetupException("UpdateResource (version) failed: " + Marshal.GetLastWin32Error());
                }
                ok = true;
            }
            finally
            {
                if (!EndUpdateResource(h, !ok) && ok)
                    throw new SetupException("EndUpdateResource failed: " + Marshal.GetLastWin32Error());
            }
        }
    }

    // ------------------------------------------------------------------ Getem integration
    /// <summary>
    /// Getem (video search & download, Python app): Icewolf's browser script (getem-tab.js) starts
    /// GetemHost.exe, which runs Getem as a local server that opens in a browser tab.
    /// </summary>
    internal static class Getem
    {
        /// <summary>True for the "Icewolf with Getem" setup.</summary>
        public static bool Bundled { get { return Res.Has("getem.zip"); } }

        /// <summary>True when the installed Icewolf has Getem (its package in Program Files). Used by Icewolf.exe.</summary>
        public static bool Installed
        {
            get { return File.Exists(Paths.GetemPackage) && File.Exists(Paths.GetemPackageVersion); }
        }

        /// <summary>Getem's program parts in its folder. Everything else there (config.json, sites.json,
        /// .cache with the download list, downloads/) belongs to the user and is never touched.</summary>
        private static readonly string[] ProgramParts =
            { "python", ".tools", "getem", "ui", "README.md", "icewolf_server.py", "server.py" };
        /// <summary>Program files of Getem before Icewolf 2.0 (Python environment installed on first use).</summary>
        private static readonly string[] LegacyParts =
            { ".venv", "app.py", "catalog.py", "discovery.py", "plex_download.py", "pluto_catalog.py", "pluto_download.py",
              "tiktok_download.py", "Start.cmd", "Update.cmd", "Aktualisieren.cmd", "requirements.txt", ".setup-running",
              "__pycache__" };
        /// <summary>Held (opened exclusively) while Getem's files are replaced; GetemHost.exe waits for it.</summary>
        public const string UpdateLockName = ".icewolf-updating";
        private const string VersionStampName = "icewolf-getem-version.txt";

        [DllImport("shell32.dll")]
        private static extern int SHGetKnownFolderPath([MarshalAs(UnmanagedType.LPStruct)] Guid id, uint flags, IntPtr token, out IntPtr path);
        private static readonly Guid FOLDERID_Downloads = new Guid("374DE290-123F-4565-9164-39C4925E467B");

        /// <summary>
        /// Checks whether this user's Getem folder has the Getem version of this Icewolf. If not, it takes the
        /// update lock (so GetemHost.exe waits) and returns the pending update; Run() does the slow part later,
        /// after the browser has started. Returns null when Getem is up to date.
        /// </summary>
        public static PendingUpdate PrepareUpdate(Action<string> log)
        {
            if (!Installed) return null;
            return PrepareUpdate(Paths.GetemDir, Paths.GetemPackage, Paths.GetemPackageVersion, log);
        }

        /// <summary>Same, for any folders (used by the tests).</summary>
        public static PendingUpdate PrepareUpdate(string target, string package, string versionFile, Action<string> log)
        {
            string version = File.ReadAllText(versionFile).Trim();
            string stamp = Path.Combine(target, VersionStampName);
            bool ready = File.Exists(Path.Combine(target, "getem", "app.py")) &&
                         File.Exists(Path.Combine(target, "python", "pythonw.exe")) &&
                         File.Exists(stamp) && File.ReadAllText(stamp).Trim() == version;
            if (ready) return null;
            Directory.CreateDirectory(target);
            FileStream lockFile;
            try
            {
                lockFile = new FileStream(Path.Combine(target, UpdateLockName), FileMode.Create, FileAccess.Write,
                                          FileShare.None, 1, FileOptions.DeleteOnClose);
            }
            catch (IOException)
            {
                log("Getem is already being updated by another Icewolf start");
                return null;
            }
            return new PendingUpdate(target, package, version, lockFile, log);
        }

        internal sealed class PendingUpdate : IDisposable
        {
            private readonly string target, package, version;
            private readonly FileStream lockFile;
            private readonly Action<string> log;

            public PendingUpdate(string target, string package, string version, FileStream lockFile, Action<string> log)
            {
                this.target = target; this.package = package; this.version = version; this.lockFile = lockFile; this.log = log;
            }

            public void Dispose() { lockFile.Dispose(); }

            /// <summary>Unpacks Getem into a side folder, then swaps only the program parts. If Getem is
            /// running (files in use), nothing changes and the update follows on the next start.</summary>
            public void Run()
            {
                // leftovers of an interrupted earlier update
                foreach (string d in Directory.GetDirectories(target, ".new-*")) Engine.DeleteDir(d);
                foreach (string d in Directory.GetDirectories(target, ".old-*")) Engine.DeleteDir(d);

                string id = Guid.NewGuid().ToString("N").Substring(0, 8);
                string staging = Path.Combine(target, ".new-" + id);
                string old = Path.Combine(target, ".old-" + id);
                log("Unpacking Getem " + version + " into " + target);
                try
                {
                    Engine.SafeExtract(package, staging, null);
                    if (!File.Exists(Path.Combine(staging, "getem", "app.py")) ||
                        !File.Exists(Path.Combine(staging, "python", "pythonw.exe")))
                        throw new SetupException("Getem's package is incomplete. Please reinstall Icewolf.");

                    var moved = new List<string>();
                    Directory.CreateDirectory(old);
                    try
                    {
                        foreach (string part in ProgramParts)
                            if (MoveEntry(Path.Combine(target, part), Path.Combine(old, part))) moved.Add(part);
                    }
                    catch (Exception ex)
                    {
                        if (!(ex is IOException) && !(ex is UnauthorizedAccessException)) throw;
                        // Getem is running (its files are in use): put everything back, try again next start
                        foreach (string part in moved) MoveEntry(Path.Combine(old, part), Path.Combine(target, part));
                        log("Getem is running - its update follows on the next Icewolf start (" + ex.Message + ")");
                        return;
                    }
                    foreach (string part in ProgramParts)
                        MoveEntry(Path.Combine(staging, part), Path.Combine(target, part));

                    if (Directory.Exists(Path.Combine(target, ".venv")) || File.Exists(Path.Combine(target, "app.py")))
                    {
                        log("Removing the program files of the previous Getem (its Python environment)");
                        foreach (string part in LegacyParts)
                        {
                            string p = Path.Combine(target, part);
                            if (Directory.Exists(p)) Engine.DeleteDir(p); else Engine.TryDeleteFile(p);
                        }
                    }
                    WriteDefaultSettings(target);
                    File.WriteAllText(Path.Combine(target, VersionStampName), version);
                    log("Getem " + version + " ready: " + target);
                }
                finally
                {
                    Engine.DeleteDir(staging);
                    Engine.DeleteDir(old);
                }
            }
        }

        /// <summary>Moves a file or folder; false when there is nothing to move.</summary>
        private static bool MoveEntry(string from, string to)
        {
            if (Directory.Exists(from)) { Directory.Move(from, to); return true; }
            if (File.Exists(from)) { File.Move(from, to); return true; }
            return false;
        }

        /// <summary>A fresh Getem saves downloads to "Downloads\Getem" (Getem's own default is a folder
        /// inside its program folder). Settings of an earlier Getem (.cache\settings.json) are taken over
        /// by Getem itself.</summary>
        private static void WriteDefaultSettings(string target)
        {
            string config = Path.Combine(target, "config.json");
            if (File.Exists(config) || File.Exists(Path.Combine(target, ".cache", "settings.json"))) return;
            var cfg = new Dictionary<string, object>();
            cfg["folder"] = Path.Combine(DownloadsFolder(), "Getem");
            File.WriteAllText(config, new JavaScriptSerializer().Serialize(cfg), new UTF8Encoding(false));
        }

        /// <summary>Removes the native messaging registration of Icewolf versions before 1.3.</summary>
        public static void UnregisterHost(RegistryHive hive)
        {
            try
            {
                using (RegistryKey root = RegistryKey.OpenBaseKey(hive, RegistryView.Registry64))
                    root.DeleteSubKeyTree(Paths.LegacyNativeHostsKey, false);
            }
            catch { }
        }

        private static string DownloadsFolder()
        {
            IntPtr p;
            if (SHGetKnownFolderPath(FOLDERID_Downloads, 0, IntPtr.Zero, out p) == 0 && p != IntPtr.Zero)
            {
                try { return Marshal.PtrToStringUni(p); }
                finally { Marshal.FreeCoTaskMem(p); }
            }
            return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Downloads");
        }
    }

    // ------------------------------------------------------------------ portable launcher
    /// <summary>
    /// Icewolf Portable: everything lives next to Icewolf.exe (engine, profile, settings),
    /// no installation and no administrator rights. Updates are downloaded and verified
    /// automatically after the browser has been closed.
    /// </summary>
    internal static class Portable
    {
        public const string TaskbarId = "Icewolf.Portable";

        private static string Root      { get { return Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location); } }
        private static string Engine_   { get { return Path.Combine(Root, "engine"); } }
        private static string Profile   { get { return Path.Combine(Root, "profile"); } }
        private static string Addons    { get { return Path.Combine(Root, "icewolf-policies.json"); } }
        private static string VersionFile { get { return Path.Combine(Root, "engine-version.txt"); } }
        private static string CheckFile { get { return Path.Combine(Root, "last-update-check.txt"); } }
        private static string LockFile  { get { return Path.Combine(Root, "updating.lock"); } }
        private static string LogFile   { get { return Path.Combine(Root, "update-log.txt"); } }

        public static int Run(string[] args)
        {
            // Used by the build script to brand the engine before zipping the portable version
            if (args.Length == 2 && string.Equals(args[0], "/brand-engine", StringComparison.OrdinalIgnoreCase))
            {
                try { Rebrand.Apply(args[1]); return 0; } catch { return 1; }
            }
            if (args.Length == 2 && string.Equals(args[0], "/install-getem", StringComparison.OrdinalIgnoreCase))
            {
                try { Rebrand.SetLog(args[1]); Rebrand.InstallGetemButton(args[1]); return 0; } catch { return 1; }
            }
            if (args.Length == 2 && string.Equals(args[0], "/install-getem-tab", StringComparison.OrdinalIgnoreCase))
            {
                try { Rebrand.SetLog(args[1]); Rebrand.InstallScripts(args[1]); return 0; } catch { return 1; }
            }

            try { Engine.Recover(Engine_, Log); } catch (Exception ex) { Log("Recovery: " + ex.Message); }
            if (!File.Exists(Path.Combine(Engine_, Rebrand.BrandedExeName)) && File.Exists(Path.Combine(Engine_, "librewolf.exe")))
            {
                try { Rebrand.Apply(Engine_); Engine.DeleteDir(Path.Combine(Profile, "startupCache")); }
                catch (Exception ex) { Log("Branding: " + ex.Message); }
            }
            string exe = Path.Combine(Engine_, Rebrand.BrandedExeName);
            if (!File.Exists(exe))
            {
                MessageBox.Show("The Icewolf engine folder is missing. Please extract the complete Icewolf Portable zip.",
                                "Icewolf Portable", MessageBoxButton.OK, MessageBoxImage.Error);
                return 1;
            }

            // One "owner" launcher per portable folder watches the browser and runs updates afterwards.
            string mutexName = @"Local\IcewolfPortable-" + PathHash(Root);
            bool owner;
            using (var mutex = new Mutex(true, mutexName, out owner))
            {
                if (!owner)
                {
                    WaitForUpdateToFinish();
                    StartBrowser(exe, args);       // hands the request to the running instance
                    return 0;
                }

                WaitForUpdateToFinish();
                try { UserLauncher.RemoveOldUserJs(Profile); } catch (Exception ex) { Log("Old user.js: " + ex.Message); }
                try { Engine.MergePolicies(Engine_, Addons); } catch (Exception ex) { Log("Policies: " + ex.Message); }
                try { SetTaskbarId(); } catch { }
                // Self-repair: Icewolf's browser scripts (Getem button / menu, no pin prompts) must
                // match this version - e.g. after an engine update or a manual file change.
                try { Rebrand.SetLog(Engine_); Rebrand.InstallScripts(Engine_); } catch (Exception ex) { Log("Browser scripts: " + ex.Message); }
                // A taskbar pin of an Icewolf Portable copy that was moved/re-extracted points to a
                // folder that no longer exists - point it at this copy again (icon comes back).
                try { RepairTaskbarPins(); } catch (Exception ex) { Log("Taskbar pin: " + ex.Message); }
                StartBrowser(exe, args);

                // Wait until every browser process of this portable folder has closed
                Thread.Sleep(5000);
                while (Engine.BrowserRunning(Engine_)) Thread.Sleep(3000);

                if (!HasArg(args, "/noupdate") && UpdateDue()) UpdateNow();
                mutex.ReleaseMutex();
            }
            return 0;
        }

        private static void StartBrowser(string exe, string[] args)
        {
            var psi = new ProcessStartInfo(exe, Engine.BrowserCommandLine(Profile, args));
            psi.UseShellExecute = false;
            psi.WorkingDirectory = Engine_;
            Process.Start(psi).Dispose();
        }

        private static void RepairTaskbarPins()
        {
            string pins = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                                       "Microsoft", "Internet Explorer", "Quick Launch", "User Pinned", "TaskBar");
            if (!Directory.Exists(pins)) return;
            string launcher = Assembly.GetExecutingAssembly().Location;
            foreach (string lnk in Directory.GetFiles(pins, "*.lnk"))
            {
                if (Path.GetFileName(lnk).IndexOf("Icewolf", StringComparison.OrdinalIgnoreCase) < 0) continue;
                string target = ShellLink.GetTarget(lnk);
                if (string.IsNullOrEmpty(target) || File.Exists(target)) continue;          // still valid
                string name = Path.GetFileName(target);
                if (!name.Equals("Icewolf.exe", StringComparison.OrdinalIgnoreCase)) continue;   // not ours
                // a pin of the installed Icewolf (Program Files) is left alone, even if it was uninstalled
                string pf = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
                if (!string.IsNullOrEmpty(pf) && target.StartsWith(pf.TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase)) continue;
                ShellLink.Retarget(lnk, launcher, Root, launcher);
                Log("Taskbar pin repaired: " + Path.GetFileName(lnk) + " -> " + launcher);
            }
        }

        /// <summary>Taskbar identity (current user only, no admin): matches the Icewolf window icon.</summary>
        private static void SetTaskbarId()
        {
            foreach (string keyPath in Engine.TaskbarKeyPaths(Engine_))
            {
                using (RegistryKey hkcu = RegistryKey.OpenBaseKey(RegistryHive.CurrentUser, RegistryView.Registry64))
                using (RegistryKey k = hkcu.CreateSubKey(keyPath))
                {
                    // drop entries of this portable copy from other drive letters / folders that no longer exist
                    foreach (string name in k.GetValueNames())
                        if (TaskbarId.Equals(k.GetValue(name) as string) && !Directory.Exists(name))
                            k.DeleteValue(name, false);
                    k.SetValue(Engine_, TaskbarId, RegistryValueKind.String);
                }
            }
        }

        private static bool UpdateDue()
        {
            try
            {
                if (!File.Exists(CheckFile)) return true;
                DateTime last;
                if (!DateTime.TryParse(File.ReadAllText(CheckFile).Trim(), CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out last)) return true;
                return (DateTime.UtcNow - last).TotalHours >= 12;
            }
            catch { return true; }
        }

        private static void UpdateNow()
        {
            string tmp = Path.Combine(Root, ".update-tmp");
            try
            {
                File.WriteAllText(CheckFile, DateTime.UtcNow.ToString("o", CultureInfo.InvariantCulture));
                string installed = File.Exists(VersionFile) ? File.ReadAllText(VersionFile).Trim() : "0";
                string latest = Updater.LatestVersion();
                if (Updater.CompareVersions(latest, installed) <= 0) { Log("Up to date (" + installed + ")."); Updater.WriteStatus(Engine_, "", latest, ""); return; }

                Log("Updating engine " + installed + " -> " + latest);
                Engine.DeleteDir(tmp);
                Directory.CreateDirectory(tmp);
                if (Engine.MarkedVersion(Engine.ReadyDir(Engine_)) != latest)
                    Updater.DownloadVerifyPrepare(latest, Engine_, Addons, tmp, Log);
                if (Engine.BrowserRunning(Engine_)) { Log("Icewolf was started meanwhile - the update is installed after it is closed."); Engine.TryDeleteFile(CheckFile); return; }
                File.WriteAllText(LockFile, latest);         // the launcher waits for the swap
                Engine.SwapEngine(Engine_);
                File.WriteAllText(VersionFile, latest);
                Updater.WriteStatus(Engine_, "", latest, "");
                Log("Update to " + latest + " installed and verified.");
            }
            catch (Exception ex) { Log("ERROR: " + ex.Message); Updater.WriteStatus(Engine_, null, null, ex.Message); }
            finally
            {
                Engine.DeleteDir(tmp);
                Engine.TryDeleteFile(LockFile);
            }
        }

        private static void WaitForUpdateToFinish()
        {
            for (int i = 0; i < 240 && File.Exists(LockFile); i++)
            {
                // a lock older than 30 minutes is left over from an interrupted update
                if ((DateTime.Now - File.GetLastWriteTime(LockFile)).TotalMinutes > 30) { Engine.TryDeleteFile(LockFile); break; }
                Thread.Sleep(500);
            }
        }

        private static bool HasArg(string[] args, string name) { return Program.HasArg(args, name); }

        private static string PathHash(string path)
        {
            using (var sha = SHA256.Create())
            {
                byte[] h = sha.ComputeHash(Encoding.UTF8.GetBytes(path.ToLowerInvariant()));
                return BitConverter.ToString(h, 0, 8).Replace("-", "");
            }
        }

        private static void Log(string msg)
        {
            try
            {
                if (File.Exists(LogFile) && new FileInfo(LogFile).Length > 256 * 1024) File.Delete(LogFile);
                File.AppendAllText(LogFile, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture) + "  " + msg + "\r\n");
            }
            catch { }
        }
    }

    // ------------------------------------------------------------------ default browser
    /// <summary>
    /// Registers Icewolf with Windows as a browser, so the user can choose it under Settings > Apps >
    /// Default apps. Nothing is changed for the user: Windows only allows the user to pick the default.
    /// </summary>
    internal static class DefaultBrowser
    {
        public const string OpenSwitch = "/open";
        private const string Client = @"SOFTWARE\Clients\StartMenuInternet\Icewolf";
        private const string Registered = @"SOFTWARE\RegisteredApplications";
        private const string HtmlId = "IcewolfHTML", UrlId = "IcewolfURL";
        private static readonly string[] FileTypes = { ".htm", ".html", ".shtml", ".xht", ".xhtml" };

        [DllImport("shell32.dll")]
        private static extern void SHChangeNotify(int eventId, uint flags, IntPtr item1, IntPtr item2);

        /// <summary>root: HKEY_LOCAL_MACHINE (a test can pass another key).</summary>
        public static void Register(RegistryKey root, string launcher, string icon)
        {
            string open = "\"" + launcher + "\" " + OpenSwitch + " \"%1\"";
            foreach (string id in new string[] { HtmlId, UrlId })
                using (RegistryKey k = root.CreateSubKey(@"SOFTWARE\Classes\" + id))
                {
                    k.SetValue("", id == UrlId ? "Icewolf URL" : "Icewolf HTML Document");
                    if (id == UrlId) k.SetValue("URL Protocol", "");
                    SetDefault(k, "DefaultIcon", icon);
                    SetDefault(k, @"shell\open\command", open);
                }
            using (RegistryKey c = root.CreateSubKey(Client))
            {
                c.SetValue("", "Icewolf");
                SetDefault(c, "DefaultIcon", icon);
                SetDefault(c, @"shell\open\command", "\"" + launcher + "\"");
                using (RegistryKey cap = c.CreateSubKey("Capabilities"))
                {
                    cap.SetValue("ApplicationName", "Icewolf");
                    cap.SetValue("ApplicationDescription", "Icewolf - private web browser");
                    cap.SetValue("ApplicationIcon", icon);
                    using (RegistryKey f = cap.CreateSubKey("FileAssociations")) foreach (string t in FileTypes) f.SetValue(t, HtmlId);
                    using (RegistryKey u = cap.CreateSubKey("URLAssociations")) foreach (string t in new string[] { "http", "https" }) u.SetValue(t, UrlId);
                    using (RegistryKey m = cap.CreateSubKey("StartMenu")) m.SetValue("StartMenuInternet", "Icewolf");
                }
            }
            using (RegistryKey r = root.CreateSubKey(Registered)) r.SetValue("Icewolf", Client + @"\Capabilities");
            SHChangeNotify(0x08000000, 0, IntPtr.Zero, IntPtr.Zero);
        }

        public static void Unregister(RegistryKey root)
        {
            root.DeleteSubKeyTree(Client, false);
            foreach (string id in new string[] { HtmlId, UrlId }) root.DeleteSubKeyTree(@"SOFTWARE\Classes\" + id, false);
            using (RegistryKey r = root.OpenSubKey(Registered, true)) if (r != null) r.DeleteValue("Icewolf", false);
            SHChangeNotify(0x08000000, 0, IntPtr.Zero, IntPtr.Zero);
        }

        private static void SetDefault(RegistryKey parent, string sub, string value)
        {
            using (RegistryKey k = parent.CreateSubKey(sub)) k.SetValue("", value);
        }

        /// <summary>
        /// "/open TARGET" comes from Windows, but the target can be written by any other program or web page.
        /// Exactly one target is accepted - a web address or an existing web page file - and nothing else, so
        /// it can never smuggle in browser switches.
        /// </summary>
        public static string[] SafeTarget(string[] args)
        {
            var none = new string[0];
            if (args.Length < 2 || !string.Equals(args[0], OpenSwitch, StringComparison.OrdinalIgnoreCase)) return none;
            string t = args[1];
            if (t.IndexOf('"') >= 0) return none;
            if (Regex.IsMatch(t, @"^https?://[^\s]+$", RegexOptions.IgnoreCase)) return new string[] { t };
            try
            {
                if (Path.IsPathRooted(t) && File.Exists(t) &&
                    Array.IndexOf(FileTypes, Path.GetExtension(t).ToLowerInvariant()) >= 0) return new string[] { Path.GetFullPath(t) };
            }
            catch (ArgumentException) { }
            catch (NotSupportedException) { }
            return none;
        }
    }

    // ------------------------------------------------------------------ installed version: per-user launcher
    /// <summary>
    /// Program Files\Icewolf\Icewolf.exe - what the Start menu, desktop and taskbar shortcuts start.
    /// Runs as the normal user (no administrator rights). For whoever starts it, it prepares that
    /// user's own profile (settings file, theme, icons) and - in the Getem Edition - Getem's program
    /// files, whenever this Icewolf version changes them; then it starts the browser.
    /// This used to be done by the setup as administrator, which wrote into the folders of the
    /// account that approved the UAC prompt (not necessarily the user) and could be redirected.
    /// </summary>
    internal static class UserLauncher
    {
        private static readonly string[] LayerResources =
            { "userChrome.css", "userContent.css", "icewolf.ico" };

        public static int Run(string[] args)
        {
            try { EnsureUserSetup(); }
            catch (Exception ex) { Log("Profile setup FAILED: " + ex.GetType().Name + ": " + ex.Message); }

            // Getem Edition: is this user's Getem folder up to date? If not, the update lock is taken now
            // (GetemHost.exe waits for it) and the slow unpacking runs after the browser has started.
            Getem.PendingUpdate getemUpdate = null;
            try { getemUpdate = Getem.PrepareUpdate(Log); }
            catch (Exception ex) { Log("Getem check FAILED: " + ex.GetType().Name + ": " + ex.Message); }

            try
            {
                // A link opened by Windows comes first: nothing in it may be read as one of Icewolf's own switches.
                if (Program.HasArg(args, DefaultBrowser.OpenSwitch)) args = DefaultBrowser.SafeTarget(args);
                if (Program.HasArg(args, "/getem"))
                {
                    // Start menu "Getem": Getem in its own window (GetemHost waits until the update is done)
                    string host = Path.Combine(Paths.GetemHostDir, "GetemHost.exe");
                    if (!File.Exists(host)) return 1;
                    var gp = new ProcessStartInfo(host, "/start");
                    gp.UseShellExecute = false;
                    gp.WorkingDirectory = Paths.GetemHostDir;
                    Process.Start(gp).Dispose();
                    return 0;
                }

                string exe = Paths.BrowserExe;
                for (int i = 0; i < 40 && !File.Exists(exe); i++) Thread.Sleep(250);     // an update is just being swapped in
                if (!File.Exists(exe))
                {
                    MessageBox.Show("Icewolf's browser engine was not found - it may be updating right now.\n\n" +
                                    "Please try again in a minute. If this keeps happening, reinstall Icewolf.",
                                    "Icewolf", MessageBoxButton.OK, MessageBoxImage.Error);
                    return 1;
                }
                var psi = new ProcessStartInfo(exe, Engine.BrowserCommandLine(Paths.ProfileDir, args));
                psi.UseShellExecute = false;
                psi.WorkingDirectory = Paths.EngineDir;
                Process.Start(psi).Dispose();
                return 0;
            }
            finally
            {
                if (getemUpdate != null)
                {
                    try { getemUpdate.Run(); }
                    catch (Exception ex) { Log("Getem update FAILED: " + ex.GetType().Name + ": " + ex.Message); }
                    finally { getemUpdate.Dispose(); }
                }
            }
        }

        /// <summary>Writes this user's Icewolf profile files if they are missing or from another Icewolf version.</summary>
        private static void EnsureUserSetup()
        {
            string prof = Paths.ProfileDir;
            string chrome = Path.Combine(prof, "chrome");
            string icons = Path.Combine(chrome, "icons", "default");
            string stampFile = Path.Combine(prof, "icewolf-layer.txt");
            string stamp = LayerStamp();

            bool changed = true;
            try { changed = !File.Exists(stampFile) || File.ReadAllText(stampFile).Trim() != stamp; } catch { }
            bool missing = !File.Exists(Path.Combine(chrome, "userChrome.css")) ||
                           !File.Exists(Path.Combine(chrome, "userContent.css"));
            if (!changed && !missing) return;

            bool owner;
            using (var mutex = new Mutex(false, @"Local\IcewolfUserSetup"))
            {
                try { owner = mutex.WaitOne(30000); }
                catch (AbandonedMutexException) { owner = true; }
                try
                {
                    Log("Setting up this user's profile (" + (changed ? "new Icewolf version" : "files missing") + ")");
                    Directory.CreateDirectory(icons);
                    RemoveOldUserJs(prof);
                    Res.Extract("userChrome.css", Path.Combine(chrome, "userChrome.css"));
                    Res.Extract("userContent.css", Path.Combine(chrome, "userContent.css"));
                    Res.Extract("icewolf.ico", Path.Combine(icons, "main-window.ico"));
                    Res.Extract("icewolf.ico", Path.Combine(icons, "default.ico"));

                    if (changed)
                    {
                        // Password manager and form history are switched off in Icewolf: remove old data files
                        foreach (string f in new string[] { "logins.json", "logins-backup.json", "autofill-profiles.json",
                                                            "formhistory.sqlite", "formhistory.sqlite-wal", "formhistory.sqlite-shm" })
                            Engine.TryDeleteFile(Path.Combine(prof, f));
                        Engine.TryDeleteFile(Path.Combine(prof, "librewolf.overrides.cfg"));   // never read (Icewolf <= 1.6)
                        Engine.DeleteDir(Path.Combine(prof, "startupCache"));
                        Engine.RemoveLegacyOverrides();
                    }

                    File.WriteAllText(stampFile, stamp);
                    Log("Profile ready: " + prof);
                }
                finally { if (owner) mutex.ReleaseMutex(); }
            }
        }

        /// <summary>
        /// Icewolf up to v1.7 kept its settings in the profile's user.js, which undid the user's own changes on
        /// every start. They are the engine's defaults now. Only Icewolf's own file is removed.
        /// </summary>
        public static void RemoveOldUserJs(string profile)
        {
            string f = Path.Combine(profile, "user.js");
            if (!File.Exists(f) || Engine.IsReparsePoint(f)) return;
            string text = File.ReadAllText(f);
            if (text.IndexOf("Icewolf - user.js", 0, Math.Min(text.Length, 400), StringComparison.Ordinal) >= 0) File.Delete(f);
        }

        /// <summary>Fingerprint of the profile files embedded in this launcher (changes with each Icewolf version).</summary>
        private static string LayerStamp()
        {
            using (var sha = SHA256.Create())
            using (var all = new MemoryStream())
            {
                foreach (string name in LayerResources)
                    using (Stream s = Res.Open(name))
                    {
                        if (s == null) continue;
                        byte[] h = sha.ComputeHash(s);
                        all.Write(h, 0, h.Length);
                    }
                return BitConverter.ToString(sha.ComputeHash(all.ToArray())).Replace("-", "");
            }
        }

        private static void Log(string msg)
        {
            try
            {
                Directory.CreateDirectory(Paths.ProfileRoot);
                string log = Path.Combine(Paths.ProfileRoot, "launcher-log.txt");
                if (File.Exists(log) && new FileInfo(log).Length > 256 * 1024) File.Delete(log);
                File.AppendAllText(log, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss", CultureInfo.InvariantCulture) + "  " + msg + "\r\n");
            }
            catch { }
        }
    }

    // ------------------------------------------------------------------ shortcuts (.lnk) with taskbar ID
    internal static class ShellLink
    {
        [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
        private class CShellLink { }

        // Mostly setters are used; the other methods are declared to keep the vtable order correct.
        [ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        private interface IShellLinkW
        {
            void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszFile, int cch, IntPtr pfd, uint fFlags);
            void GetIDList(IntPtr ppidl);
            void SetIDList(IntPtr pidl);
            void GetDescription(IntPtr pszName, int cch);
            void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string pszName);
            void GetWorkingDirectory(IntPtr pszDir, int cch);
            void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string pszDir);
            void GetArguments(IntPtr pszArgs, int cch);
            void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string pszArgs);
            void GetHotkey(IntPtr pwHotkey);
            void SetHotkey(short wHotkey);
            void GetShowCmd(IntPtr piShowCmd);
            void SetShowCmd(int iShowCmd);
            void GetIconLocation(IntPtr pszIconPath, int cch, IntPtr piIcon);
            void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string pszIconPath, int iIcon);
            void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string pszPathRel, uint dwReserved);
            void Resolve(IntPtr hwnd, uint fFlags);
            void SetPath([MarshalAs(UnmanagedType.LPWStr)] string pszFile);
        }

        [StructLayout(LayoutKind.Sequential, Pack = 4)]
        private struct PROPERTYKEY
        {
            public Guid fmtid;
            public uint pid;
        }

        [StructLayout(LayoutKind.Explicit)]
        private struct PROPVARIANT
        {
            [FieldOffset(0)] public ushort vt;
            [FieldOffset(8)] public IntPtr pointerValue;
            [FieldOffset(16)] public IntPtr padding;
        }

        [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        private interface IPropertyStore
        {
            void GetCount(out uint cProps);
            void GetAt(uint iProp, out PROPERTYKEY pkey);
            void GetValue(ref PROPERTYKEY key, out PROPVARIANT pv);
            void SetValue(ref PROPERTYKEY key, ref PROPVARIANT pv);
            void Commit();
        }

        private const ushort VT_LPWSTR = 31;

        /// <summary>Target path of an existing shortcut (null if unreadable).</summary>
        public static string GetTarget(string lnkPath)
        {
            object obj = new CShellLink();
            try
            {
                ((System.Runtime.InteropServices.ComTypes.IPersistFile)obj).Load(lnkPath, 0);
                var sb = new StringBuilder(1024);
                ((IShellLinkW)obj).GetPath(sb, sb.Capacity, IntPtr.Zero, 0x4 /* SLGP_RAWPATH */);
                return Environment.ExpandEnvironmentVariables(sb.ToString());
            }
            catch { return null; }
            finally { Marshal.FinalReleaseComObject(obj); }
        }

        /// <summary>Points an existing shortcut (e.g. a taskbar pin) to a new program; other settings stay.</summary>
        public static void Retarget(string lnkPath, string target, string workDir, string iconFile)
        {
            object obj = new CShellLink();
            try
            {
                var file = (System.Runtime.InteropServices.ComTypes.IPersistFile)obj;
                file.Load(lnkPath, 2 /* STGM_READWRITE */);
                var link = (IShellLinkW)obj;
                link.SetPath(target);
                link.SetWorkingDirectory(workDir);
                if (File.Exists(iconFile)) link.SetIconLocation(iconFile, 0);
                file.Save(lnkPath, true);
            }
            finally { Marshal.FinalReleaseComObject(obj); }
        }

        /// <summary>Plain shortcut (used for the Getem Start menu entry).</summary>
        public static void CreateSimple(string lnkPath, string target, string args, string workDir, string description, string iconFile)
        {
            object obj = new CShellLink();
            try
            {
                var link = (IShellLinkW)obj;
                link.SetPath(target);
                link.SetArguments(args);
                link.SetWorkingDirectory(workDir);
                link.SetIconLocation(iconFile ?? target, 0);
                link.SetDescription(description);
                ((System.Runtime.InteropServices.ComTypes.IPersistFile)obj).Save(lnkPath, true);
            }
            finally { Marshal.FinalReleaseComObject(obj); }
        }

        public static void Create(string lnkPath)
        {
            object obj = new CShellLink();
            try
            {
                var link = (IShellLinkW)obj;
                // The unelevated launcher prepares the profile of whoever clicks it, then starts the browser
                link.SetPath(Paths.LauncherExe);
                link.SetWorkingDirectory(Paths.InstallDir);
                link.SetIconLocation(Paths.IconFile, 0);
                link.SetDescription("Icewolf - private, fast, secure");

                string appUserModelId = Paths.TaskbarId;
                if (!string.IsNullOrEmpty(appUserModelId))
                {
                    var store = (IPropertyStore)obj;
                    var key = new PROPERTYKEY();
                    key.fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3");   // System.AppUserModel.ID
                    key.pid = 5;
                    var pv = new PROPVARIANT();
                    pv.vt = VT_LPWSTR;
                    pv.pointerValue = Marshal.StringToCoTaskMemUni(appUserModelId);
                    try
                    {
                        store.SetValue(ref key, ref pv);
                        store.Commit();
                    }
                    finally { Marshal.FreeCoTaskMem(pv.pointerValue); }
                }

                ((System.Runtime.InteropServices.ComTypes.IPersistFile)obj).Save(lnkPath, true);
            }
            finally { Marshal.FinalReleaseComObject(obj); }
        }
    }

    // ------------------------------------------------------------------ theme
    internal static class Theme
    {
        public static readonly Brush Text   = Make("#E8F5FF");
        public static readonly Brush Muted  = Make("#9CC3E8");
        public static readonly Brush Dim    = Make("#6F93BC");
        public static readonly Brush Accent = Make("#2F8CFF");
        public static readonly Brush Glow   = Make("#00D5FF");
        public static readonly Brush Line   = Make("#3A6696");
        public static readonly Brush Bad    = Make("#FF9C9C");
        public static readonly Brush None   = Brushes.Transparent;

        public static Brush Make(string hex)
        {
            var b = (Brush)new BrushConverter().ConvertFromString(hex);
            b.Freeze();
            return b;
        }

        public static Brush Linear(string from, string to, double angle)
        {
            var g = new LinearGradientBrush((Color)ColorConverter.ConvertFromString(from),
                                            (Color)ColorConverter.ConvertFromString(to), angle);
            g.Freeze();
            return g;
        }

        public static readonly FontFamily Ui      = new FontFamily("Segoe UI Variable Text, Segoe UI");
        public static readonly FontFamily Display = new FontFamily("Segoe UI Variable Display, Segoe UI");
        public static readonly FontFamily Icons   = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets");
    }

    // ------------------------------------------------------------------ controls
    internal sealed class FrostButton : Border
    {
        public event EventHandler Click;
        private readonly Brush normal, hover, press;
        private bool pressed, enabled = true;

        public FrostButton(string caption, bool primary)
        {
            CornerRadius = new CornerRadius(7);
            Padding = new Thickness(24, 9, 24, 10);
            MinWidth = 112;
            Margin = new Thickness(10, 0, 0, 0);
            Cursor = Cursors.Hand;
            if (primary)
            {
                normal = Theme.Linear("#2F8CFF", "#00B4F0", 0);
                hover  = Theme.Linear("#4A9CFF", "#21C4FA", 0);
                press  = Theme.Linear("#2378E0", "#0098CC", 0);
                Effect = new DropShadowEffect { Color = Color.FromRgb(0, 170, 255), BlurRadius = 14, ShadowDepth = 0, Opacity = 0.45 };
            }
            else
            {
                normal = Theme.Make("#132D55");
                hover  = Theme.Make("#1B3C6E");
                press  = Theme.Make("#0F2445");
                BorderBrush = Theme.Make("#335F96");
                BorderThickness = new Thickness(1);
            }
            Background = normal;
            Child = new TextBlock
            {
                Text = caption,
                Foreground = Brushes.White,
                FontSize = 13.5,
                FontWeight = FontWeights.SemiBold,
                HorizontalAlignment = HorizontalAlignment.Center
            };

            MouseEnter += delegate { if (enabled) Background = pressed ? press : hover; };
            MouseLeave += delegate { Background = normal; };
            MouseLeftButtonDown += (s, e) =>
            {
                e.Handled = true;
                if (!enabled) return;
                pressed = true;
                Background = press;
                CaptureMouse();
            };
            MouseLeftButtonUp += (s, e) =>
            {
                e.Handled = true;
                if (!pressed) return;
                pressed = false;
                ReleaseMouseCapture();
                Point p = e.GetPosition(this);
                bool inside = p.X >= 0 && p.Y >= 0 && p.X <= ActualWidth && p.Y <= ActualHeight;
                Background = inside ? hover : normal;
                if (inside && enabled && Click != null) Click(this, EventArgs.Empty);
            };
        }

        public bool IsActive
        {
            set { enabled = value; Opacity = value ? 1.0 : 0.45; Cursor = value ? Cursors.Hand : Cursors.Arrow; }
        }
    }

    internal sealed class GlyphButton : Border
    {
        public event EventHandler Click;

        public GlyphButton(string glyph, bool isClose)
        {
            Width = 40; Height = 30;
            CornerRadius = new CornerRadius(6);
            Background = Theme.None;
            Cursor = Cursors.Hand;
            Child = new TextBlock
            {
                Text = glyph, FontFamily = Theme.Icons, FontSize = 10,
                Foreground = Theme.Muted,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center
            };
            Brush hover = isClose ? Theme.Make("#C42B1C") : Theme.Make("#1B3C6E");
            MouseEnter += delegate { Background = hover; };
            MouseLeave += delegate { Background = Theme.None; };
            MouseLeftButtonDown += (s, e) => { e.Handled = true; };
            MouseLeftButtonUp += (s, e) => { e.Handled = true; if (Click != null) Click(this, EventArgs.Empty); };
        }
    }

    internal sealed class FrostCheck : StackPanel
    {
        private bool isChecked;
        private readonly Border box;
        private readonly TextBlock tick;

        public FrostCheck(string label, bool initial)
        {
            Orientation = Orientation.Horizontal;
            Margin = new Thickness(0, 7, 0, 0);
            Background = Theme.None;
            Cursor = Cursors.Hand;

            box = new Border
            {
                Width = 19, Height = 19,
                CornerRadius = new CornerRadius(5),
                BorderThickness = new Thickness(1.5),
                VerticalAlignment = VerticalAlignment.Center
            };
            tick = new TextBlock
            {
                Text = "", FontFamily = Theme.Icons, FontSize = 11,
                Foreground = Brushes.White,
                HorizontalAlignment = HorizontalAlignment.Center,
                VerticalAlignment = VerticalAlignment.Center
            };
            box.Child = tick;
            Children.Add(box);
            Children.Add(new TextBlock
            {
                Text = label, Foreground = Theme.Text, FontSize = 13.5,
                Margin = new Thickness(11, 0, 0, 0),
                VerticalAlignment = VerticalAlignment.Center,
                TextWrapping = TextWrapping.Wrap, MaxWidth = 400
            });

            MouseLeftButtonDown += (s, e) => { e.Handled = true; };
            MouseLeftButtonUp += (s, e) => { e.Handled = true; IsChecked = !IsChecked; };
            IsChecked = initial;
        }

        public bool IsChecked
        {
            get { return isChecked; }
            set
            {
                isChecked = value;
                box.Background = value ? Theme.Accent : Theme.None;
                box.BorderBrush = value ? Theme.Accent : Theme.Line;
                tick.Visibility = value ? Visibility.Visible : Visibility.Hidden;
            }
        }
    }

    internal sealed class FrostProgress : Grid
    {
        private readonly Border fill;
        private double current;

        public FrostProgress()
        {
            Height = 8;
            Children.Add(new Border { CornerRadius = new CornerRadius(4), Background = Theme.Make("#12294D") });
            fill = new Border
            {
                CornerRadius = new CornerRadius(4),
                HorizontalAlignment = HorizontalAlignment.Left,
                Width = 0,
                Background = Theme.Linear("#2F8CFF", "#00D5FF", 0),
                Effect = new DropShadowEffect { Color = Color.FromRgb(0, 213, 255), BlurRadius = 12, ShadowDepth = 0, Opacity = 0.75 }
            };
            Children.Add(fill);
            SizeChanged += delegate { Apply(false); };
        }

        public double Value
        {
            get { return current; }
            set { current = Math.Max(current, Math.Max(0, Math.Min(1, value))); Apply(true); }
        }

        private void Apply(bool animate)
        {
            double target = ActualWidth * current;
            if (animate)
            {
                var a = new DoubleAnimation(target, TimeSpan.FromMilliseconds(450));
                a.EasingFunction = new CubicEase { EasingMode = EasingMode.EaseOut };
                fill.BeginAnimation(WidthProperty, a);
            }
            else
            {
                fill.BeginAnimation(WidthProperty, null);
                fill.Width = target;
            }
        }
    }

    // ------------------------------------------------------------------ main window
    internal sealed class SetupWindow : Window
    {
        private readonly bool uninstallMode;
        private bool busy;
        private readonly Grid content;
        private readonly StackPanel buttons;
        private readonly TextBlock note;
        private readonly GlyphButton closeButton;

        public SetupWindow(bool uninstall)
        {
            uninstallMode = uninstall;
            Title = uninstall ? "Icewolf Uninstall" : "Icewolf Setup";
            WindowStyle = WindowStyle.None;
            AllowsTransparency = true;
            Background = Theme.None;
            ResizeMode = ResizeMode.NoResize;
            Width = 812; Height = 532;
            WindowStartupLocation = WindowStartupLocation.CenterScreen;
            FontFamily = Theme.Ui;
            UseLayoutRounding = true;
            SnapsToDevicePixels = true;

            try
            {
                using (Stream s = Res.Open("icewolf.ico"))
                    if (s != null) Icon = BitmapFrame.Create(s, BitmapCreateOptions.None, BitmapCacheOption.OnLoad);
            }
            catch { }

            // window shell with rounded corners + soft shadow
            var shell = new Border
            {
                Margin = new Thickness(16),
                CornerRadius = new CornerRadius(14),
                BorderThickness = new Thickness(1),
                BorderBrush = Theme.Make("#553A7BC8"),
                Background = Theme.Linear("#0C2244", "#060F22", 90),
                Effect = new DropShadowEffect { BlurRadius = 24, ShadowDepth = 0, Opacity = 0.6, Color = Colors.Black }
            };
            Content = shell;

            var root = new Grid();
            shell.Child = root;
            root.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(262) });
            root.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });

            // left artwork
            var art = new Border { CornerRadius = new CornerRadius(13, 0, 0, 13), Background = Theme.Make("#0A1F3E") };
            BitmapSource img = Res.Image("side.png");
            if (img != null)
                art.Background = new ImageBrush(img) { Stretch = Stretch.UniformToFill, AlignmentX = AlignmentX.Center, AlignmentY = AlignmentY.Center };
            root.Children.Add(art);
            var divider = new Border { Width = 1, HorizontalAlignment = HorizontalAlignment.Right, Background = Theme.Make("#3360B4FF") };
            root.Children.Add(divider);

            // right side
            var right = new Grid { Margin = new Thickness(38, 8, 10, 26) };
            Grid.SetColumn(right, 1);
            root.Children.Add(right);
            right.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            right.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
            right.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });

            var bar = new DockPanel { LastChildFill = false };
            closeButton = new GlyphButton("", true);
            closeButton.Click += delegate { Close(); };
            var minButton = new GlyphButton("", false);
            minButton.Click += delegate { WindowState = WindowState.Minimized; };
            DockPanel.SetDock(closeButton, Dock.Right);
            DockPanel.SetDock(minButton, Dock.Right);
            bar.Children.Add(closeButton);
            bar.Children.Add(minButton);
            bar.Children.Add(new TextBlock
            {
                Text = uninstall ? "ICEWOLF  ·  UNINSTALL" : "ICEWOLF  ·  SETUP",
                FontSize = 11, FontWeight = FontWeights.SemiBold, Foreground = Theme.Dim,
                VerticalAlignment = VerticalAlignment.Center
            });
            right.Children.Add(bar);

            content = new Grid { Margin = new Thickness(0, 16, 22, 0) };
            Grid.SetRow(content, 1);
            right.Children.Add(content);

            var bottom = new Grid { Margin = new Thickness(0, 0, 22, 0) };
            Grid.SetRow(bottom, 2);
            note = new TextBlock
            {
                FontSize = 11, Foreground = Theme.Dim, TextWrapping = TextWrapping.Wrap,
                MaxWidth = 190, VerticalAlignment = VerticalAlignment.Center, HorizontalAlignment = HorizontalAlignment.Left
            };
            buttons = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Center };
            bottom.Children.Add(note);
            bottom.Children.Add(buttons);
            right.Children.Add(bottom);

            MouseLeftButtonDown += (s, e) =>
            {
                if (e.ButtonState == MouseButtonState.Pressed) { try { DragMove(); } catch { } }
            };
            Closing += (s, e) => { if (busy) e.Cancel = true; };
            Opacity = 0;
            Loaded += delegate { BeginAnimation(OpacityProperty, new DoubleAnimation(0, 1, TimeSpan.FromMilliseconds(220))); };

            if (uninstallMode) ShowUninstallConfirm(); else ShowWelcome();
        }

        // ---------------------------------------------------------- page helpers
        private void SetPage(UIElement page, string footnote, params FrostButton[] btns)
        {
            content.Children.Clear();
            content.Children.Add(page);
            page.Opacity = 0;
            page.BeginAnimation(OpacityProperty, new DoubleAnimation(0, 1, TimeSpan.FromMilliseconds(260)));
            note.Text = footnote ?? "";
            buttons.Children.Clear();
            foreach (FrostButton b in btns) buttons.Children.Add(b);
        }

        private static StackPanel PageBase(string title, string subtitle, Brush titleBrush)
        {
            var p = new StackPanel();
            p.Children.Add(new TextBlock
            {
                Text = title, FontFamily = Theme.Display, FontSize = 28, FontWeight = FontWeights.SemiBold,
                Foreground = titleBrush ?? Theme.Text, TextWrapping = TextWrapping.Wrap
            });
            if (subtitle != null)
                p.Children.Add(new TextBlock
                {
                    Text = subtitle, FontSize = 14, Foreground = Theme.Muted, TextWrapping = TextWrapping.Wrap,
                    Margin = new Thickness(0, 8, 0, 0), LineHeight = 21
                });
            return p;
        }

        private static UIElement Feature(string glyph, string text)
        {
            var row = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(0, 9, 0, 0) };
            row.Children.Add(new Border
            {
                Width = 26, Height = 26, CornerRadius = new CornerRadius(13),
                Background = Theme.Make("#1A3D6E"),
                Child = new TextBlock
                {
                    Text = glyph, FontFamily = Theme.Icons, FontSize = 12, Foreground = Theme.Glow,
                    HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center
                }
            });
            row.Children.Add(new TextBlock
            {
                Text = text, Foreground = Theme.Text, FontSize = 13.5,
                Margin = new Thickness(12, 0, 0, 0), VerticalAlignment = VerticalAlignment.Center
            });
            return row;
        }

        private delegate void Work(Action<double, string> progress);

        private void RunWork(string title, Work work, Action onSuccess)
        {
            var page = PageBase(title, "Please wait a moment.", null);
            var status = new TextBlock { FontSize = 14, Foreground = Theme.Text, Margin = new Thickness(0, 64, 0, 0), TextTrimming = TextTrimming.CharacterEllipsis };
            var progressBar = new FrostProgress { Margin = new Thickness(0, 14, 0, 0) };
            var percent = new TextBlock { FontSize = 12, Foreground = Theme.Dim, Margin = new Thickness(0, 10, 0, 0), HorizontalAlignment = HorizontalAlignment.Right, Text = "0 %" };
            page.Children.Add(status);
            page.Children.Add(progressBar);
            page.Children.Add(percent);
            SetPage(page, null);

            busy = true;
            closeButton.Visibility = Visibility.Hidden;

            var thread = new Thread(() =>
            {
                string error = null;
                try
                {
                    work((v, msg) => Dispatcher.BeginInvoke(new Action(() =>
                    {
                        progressBar.Value = v;
                        status.Text = msg;
                        percent.Text = ((int)Math.Round(progressBar.Value * 100)).ToString(CultureInfo.InvariantCulture) + " %";
                    })));
                }
                catch (SetupException ex) { error = ex.Message; }
                catch (Exception ex)
                {
                    error = "An unexpected error occurred:" + "\n\n" + ex.Message;
                }

                Dispatcher.BeginInvoke(new Action(() =>
                {
                    busy = false;
                    closeButton.Visibility = Visibility.Visible;
                    if (error == null) onSuccess(); else ShowError(error);
                }));
            });
            thread.IsBackground = true;
            thread.SetApartmentState(ApartmentState.STA);   // WScript.Shell COM for shortcuts
            thread.Start();
        }

        // ---------------------------------------------------------- install pages
        private void ShowWelcome()
        {
            var page = PageBase("Welcome to Icewolf",
                                "A private, fast and secure browser - no telemetry, no AI, no ads.", null);
            page.Children.Add(new Border { Height = 10 });
            page.Children.Add(Feature("", "uBlock Origin ad blocker built in"));
            page.Children.Add(Feature("", "Strict tracking protection and HTTPS-only"));
            page.Children.Add(Feature("", "Debloated: no telemetry, ads or AI features"));
            page.Children.Add(Feature("", "Automatic security updates"));
            if (Getem.Bundled)
                page.Children.Add(Feature("", "Includes Getem (video search & download)"));

            page.Children.Add(new TextBlock
            {
                Text = "Install location:  " + Paths.InstallDir,
                FontSize = 12, Foreground = Theme.Dim, Margin = new Thickness(0, 22, 0, 2)
            });
            var desktop = new FrostCheck("Create a desktop shortcut", true);
            page.Children.Add(desktop);

            var cancel = new FrostButton("Cancel", false);
            cancel.Click += delegate { Close(); };
            var install = new FrostButton("Install", true);
            install.Click += delegate
            {
                bool wantDesktop = desktop.IsChecked;
                RunWork("Installing Icewolf",
                        p => Engine.Install(wantDesktop, p),
                        () => ShowFinished(wantDesktop));
            };
            SetPage(page, "Open-source engine (MPL 2.0). Independent project.", cancel, install);
        }

        private void ShowFinished(bool desktop)
        {
            var page = PageBase("Icewolf is ready",
                desktop
                    ? "You'll find Icewolf in your Start menu and on your desktop. uBlock Origin is already active."
                    : "You'll find Icewolf in your Start menu. uBlock Origin is already active.", null);
            page.Children.Add(new Border { Height = 18 });
            page.Children.Add(Feature("", "Privacy settings applied"));
            page.Children.Add(Feature("", "Ad blocker installed"));
            page.Children.Add(Feature("", "Automatic updates enabled"));
            var launch = new FrostCheck("Launch Icewolf now", true);
            launch.Margin = new Thickness(0, 26, 0, 0);
            page.Children.Add(launch);

            var finish = new FrostButton("Finish", true);
            finish.Click += delegate
            {
                if (launch.IsChecked) Engine.LaunchUnelevated();
                Close();
            };
            SetPage(page, null, finish);
        }

        private void ShowError(string message)
        {
            var page = PageBase(uninstallMode ? "Uninstall failed"
                                              : "Installation failed",
                                null, Theme.Bad);
            page.Children.Add(new TextBlock
            {
                Text = message, FontSize = 13.5, Foreground = Theme.Text, TextWrapping = TextWrapping.Wrap,
                Margin = new Thickness(0, 16, 0, 0), LineHeight = 20
            });
            var close = new FrostButton("Close", true);
            close.Click += delegate { Close(); };
            SetPage(page, null, close);
        }

        // ---------------------------------------------------------- uninstall pages
        private void ShowUninstallConfirm()
        {
            var page = PageBase("Uninstall Icewolf",
                                "This removes Icewolf and its browser engine from your PC.", null);
            var profile = new FrostCheck("Also delete my profile (bookmarks, passwords, history, settings)", false);
            profile.Margin = new Thickness(0, 30, 0, 0);
            page.Children.Add(profile);
            page.Children.Add(new TextBlock
            {
                Text = "Leave this unchecked to keep your data for a future reinstall.",
                FontSize = 12, Foreground = Theme.Dim, Margin = new Thickness(30, 4, 0, 0), TextWrapping = TextWrapping.Wrap
            });

            var cancel = new FrostButton("Cancel", false);
            cancel.Click += delegate { Close(); };
            var go = new FrostButton("Uninstall", true);
            go.Click += delegate
            {
                bool removeProfile = profile.IsChecked;
                RunWork("Uninstalling Icewolf",
                        p => Engine.Uninstall(removeProfile, p),
                        ShowUninstalled);
            };
            SetPage(page, null, cancel, go);
            Closed += delegate { Engine.ScheduleSelfDelete(); };
        }

        private void ShowUninstalled()
        {
            var page = PageBase("Icewolf was removed",
                                "Thanks for trying Icewolf.", null);
            var close = new FrostButton("Close", true);
            close.Click += delegate { Close(); };
            SetPage(page, null, close);
        }
    }
}
