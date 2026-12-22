#Requires -Version 5.1
<#
.SYNOPSIS
    Builds the standalone Icewolf setup.exe (engine: LibreWolf).

    1. Asks LibreWolf's official release feed for the newest version.
    2. Downloads LibreWolf's signed Windows portable build (HTTPS) and refuses to
       continue unless
         - its SHA256 matches the published checksum,
         - librewolf.exe, xul.dll and every .exe are signed by LibreWolf's publisher
           (OSSign / Scheibling Consulting AB), and
         - no file has a broken/tampered signature.
    3. Compiles the Icewolf setup with the C# compiler built into Windows
       (.NET Framework 4.x) - no extra software needed -> dist\IcewolfSetup-<version>.exe

.PARAMETER Version
    Optional: build a specific LibreWolf version, e.g. 161.0-1. Default: newest.
#>
[CmdletBinding()]
param([string]$Version = '')

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference    = 'SilentlyContinue'

$Root  = $PSScriptRoot
$Build = Join-Path $Root 'build'
$Dist  = Join-Path $Root 'dist'
$ExpectedSigner = 'OSSign (Scheibling Consulting AB)'   # exact O=/CN= of LibreWolf's certificate
$ReleaseApi     = 'https://librewolf.dev/api/v1/repos/librewolf/bsys6/releases/latest'
$DownloadBase   = 'https://dl.librewolf.net/librewolf/'

function Step([string]$m) { Write-Host "[build] $m" -ForegroundColor Cyan }
function Fail([string]$m) {
    Write-Host "[build] ERROR: $m" -ForegroundColor Red
    try { Stop-Transcript | Out-Null } catch { }
    exit 1
}

try { Start-Transcript -LiteralPath (Join-Path $Root 'build-log.txt') -Force | Out-Null } catch { }
trap {
    Write-Host "[build] ERROR: $($_.Exception.Message)" -ForegroundColor Red
    try { Stop-Transcript | Out-Null } catch { }
    exit 1
}
Write-Host "[build] Windows $([Environment]::OSVersion.Version), PowerShell $($PSVersionTable.PSVersion)"

[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

# ------------------------------------------------------------ C# compiler (built into Windows)
$fw   = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$csc  = Join-Path $fw 'csc.exe'
$wpf  = Join-Path $fw 'WPF'
if (-not (Test-Path -LiteralPath $csc -PathType Leaf) -or -not (Test-Path -LiteralPath (Join-Path $wpf 'PresentationFramework.dll'))) {
    Fail ".NET Framework 4.x compiler not found at $csc. It is part of Windows 10/11 - run Windows Update."
}
Step "Using built-in compiler: $csc"

# ------------------------------------------------------------ clean build folder
if (Test-Path -LiteralPath $Build) { Remove-Item -LiteralPath $Build -Recurse -Force }
New-Item -ItemType Directory -Path $Build | Out-Null
New-Item -ItemType Directory -Path $Dist -Force | Out-Null

# ------------------------------------------------------------ newest LibreWolf version
if (-not $Version) {
    Step 'Asking LibreWolf for the newest release...'
    $release = Invoke-RestMethod -Uri $ReleaseApi -UseBasicParsing -Headers @{ 'User-Agent' = 'Icewolf-Build' }
    $Version = [string]$release.tag_name
}
if ($Version -notmatch '^\d{1,4}(\.\d{1,4}){0,3}-\d{1,3}$') { Fail "Unexpected LibreWolf version: '$Version'" }
Step "LibreWolf version $Version"

# ------------------------------------------------------------ download + checksum
$file = "librewolf-$Version-windows-x86_64-portable.zip"
$zip  = Join-Path $Build 'engine.zip'
$sum  = Join-Path $Build 'engine.zip.sha256sum'
Step "Downloading $file ..."
Invoke-WebRequest -Uri ($DownloadBase + "$Version/$file") -OutFile $zip -UseBasicParsing
Invoke-WebRequest -Uri ($DownloadBase + "$Version/$file.sha256sum") -OutFile $sum -UseBasicParsing

$expected = ((Get-Content -LiteralPath $sum -Raw).Trim() -split '\s+')[0].ToLowerInvariant()
if ($expected -notmatch '^[0-9a-f]{64}$') { Fail 'The published checksum file is not valid.' }
$actual = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actual -ne $expected) {
    Remove-Item -LiteralPath $zip -Force
    Fail "Checksum mismatch - download deleted.`n        expected $expected`n        got      $actual"
}
Step 'Checksum OK'

# LibreWolf's OpenPGP signature over the whole package - the same code as in the updater. It covers what
# Windows signatures don't: omni.ja (the browser's own program code) and librewolf.cfg.
$sig = Join-Path $Build 'engine.zip.sig'
Invoke-WebRequest -Uri ($DownloadBase + "$Version/$file.sig") -OutFile $sig -UseBasicParsing
Add-Type -Path (Join-Path $Root 'setup\OpenPgp.cs') -ReferencedAssemblies 'System.Numerics.dll', 'System.Core.dll'
$keys = @([IO.File]::ReadAllText((Join-Path $Root 'setup\librewolf-signing-key.asc')))
try {   # new subkeys and revocations; only what the pinned primary key signed is accepted
    $keys += [string](Invoke-RestMethod -Uri ('https://keys.openpgp.org/vks/v1/by-fingerprint/' + [Icewolf.Setup.OpenPgp]::LibreWolfPrimaryKey) -UseBasicParsing)
} catch { Write-Host "[build] Note: LibreWolf's key could not be refreshed - using the built-in copy." -ForegroundColor Yellow }
try { $signer = [Icewolf.Setup.OpenPgp]::VerifyDetached($zip, [IO.File]::ReadAllBytes($sig), [Icewolf.Setup.OpenPgp]::LibreWolfPrimaryKey, [string[]]$keys) }
catch { Remove-Item -LiteralPath $zip -Force; Fail "LibreWolf's signature check failed - download deleted. $($_.Exception.InnerException.Message)" }
Step "LibreWolf's OpenPGP signature OK (key $signer)"

# ------------------------------------------------------------ digital signatures
Step 'Verifying digital signatures of every program file...'
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$check = Join-Path $Build 'verify'
[IO.Compression.ZipFile]::ExtractToDirectory($zip, $check)
$exe = Get-ChildItem -LiteralPath $check -Recurse -Filter 'librewolf.exe' | Select-Object -First 1
if (-not $exe) { Fail 'librewolf.exe not found in the LibreWolf package.' }
$pkg = $exe.Directory.FullName
$iniVersion = (Select-String -LiteralPath (Join-Path $pkg 'application.ini') -Pattern '^Version=(.+)$' | Select-Object -First 1).Matches[0].Groups[1].Value.Trim()
if ($iniVersion -ne ($Version -split '-')[0]) { Fail "The package contains version $iniVersion instead of $Version." }

# Same rules as Authenticode.VerifyPackage in setup\IcewolfSetup.cs (installer + updater):
#  - every .exe/.dll must be validly signed by LibreWolf's publisher (exact O=/CN= match),
#  - Microsoft's runtime files (C/C++, Windows App SDK) may be signed by Microsoft instead,
#  - only the names in $UnsignedAllowed may be unsigned (keep in sync with UnsignedAllowed in the C# file).
$UnsignedAllowed = @()
function Test-Subject([string]$subject, [string]$org) {
    $e = [regex]::Escape($org)
    return $subject -match "(^|,\s*)(O|CN)=(`"$e`"|$e)\s*(,|$)"
}
# Microsoft's C/C++ runtime and Windows App SDK runtime (same list as MicrosoftRuntimePattern in the C# file)
$msRuntime = '^(msvcp\d+(_\w+)?|vcruntime\d+(_\d+)?|ucrtbase|concrt\d+|vccorlib\d+|api-ms-win-[a-z0-9-]+|microsoft\.[a-z0-9.]+|coremessagingxp|marshal)\.dll$'
$bad = @()
Get-ChildItem -LiteralPath $pkg -Recurse -File | Where-Object { $_.Extension -in '.exe', '.dll' } | ForEach-Object {
    $s = Get-AuthenticodeSignature -LiteralPath $_.FullName
    if ($s.Status -eq [System.Management.Automation.SignatureStatus]::Valid) {
        $subj = $s.SignerCertificate.Subject
        $ok = (Test-Subject $subj $ExpectedSigner) -or (($_.Name -match $msRuntime) -and (Test-Subject $subj 'Microsoft Corporation'))
        if (-not $ok) { $bad += "$($_.Name): signed by '$subj'" }
    } elseif ($s.Status -eq [System.Management.Automation.SignatureStatus]::NotSigned -and ($UnsignedAllowed -contains $_.Name.ToLowerInvariant())) {
        Write-Host "[build] Note: $($_.Name) is unsigned (on the allowed list)" -ForegroundColor Yellow
    } else {
        $bad += "$($_.Name): $($s.Status)"
    }
}
if ($bad.Count -gt 0) { Fail ("Signature check failed:`n        " + ($bad -join "`n        ")) }
$subject = (Get-AuthenticodeSignature -LiteralPath (Join-Path $pkg 'librewolf.exe')).SignerCertificate.Subject
Step "Main program files signed by: $subject"

# ------------------------------------------------------------ assets + version info
$cfg = Join-Path $Root 'icewolf\config'
foreach ($f in 'policies.json', 'defaults.cfg', 'userChrome.css', 'userContent.css', 'librewolf.overrides.cfg') {
    Copy-Item -LiteralPath (Join-Path $cfg $f) -Destination (Join-Path $Build $f)
}
Copy-Item -LiteralPath (Join-Path $Root 'setup\assets\icewolf.ico') -Destination (Join-Path $Build 'icewolf.ico')
Copy-Item -LiteralPath (Join-Path $Root 'setup\assets\side.png')    -Destination (Join-Path $Build 'side.png')
$null = Get-Content -LiteralPath (Join-Path $Build 'policies.json') -Raw | ConvertFrom-Json   # must be valid JSON

# Zip a folder with "/" as path separator. ZipFile.CreateFromDirectory in Windows PowerShell 5
# (.NET Framework) writes "\", which other unzip tools treat as part of the file name.
function New-ZipFromFolder([string]$src, [string]$zipPath) {
    if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
    $base = (Resolve-Path -LiteralPath $src).Path.TrimEnd('\') + '\'
    $zip = [IO.Compression.ZipFile]::Open($zipPath, [IO.Compression.ZipArchiveMode]::Create)
    try {
        Get-ChildItem -LiteralPath $src -Recurse -Force | ForEach-Object {
            $rel = $_.FullName.Substring($base.Length).Replace('\', '/')
            if ($_.PSIsContainer) {
                if (-not (Get-ChildItem -LiteralPath $_.FullName -Force | Select-Object -First 1)) { [void]$zip.CreateEntry($rel + '/') }
            } else {
                [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, $_.FullName, $rel, [IO.Compression.CompressionLevel]::Optimal)
            }
        }
    } finally { $zip.Dispose() }
}

# ------------------------------------------------------------ Getem (only in the "with Getem" project)
# Project Icewolf (main repository) contains no Getem files and builds the two plain versions.
# The Getem edition (separate repository) contains them and builds the Getem versions.
$WithGetem = $true
foreach ($need in 'icewolf\getem\getem\app.py', 'icewolf\getem\build.py', 'icewolf\getem-tab\server.py',
                  'icewolf\getem-tab\build_runtime.py', 'setup\GetemHost.cs') {
    if (-not (Test-Path -LiteralPath (Join-Path $Root $need))) { $WithGetem = $false }
}

# Downloads Getem's build needs, pinned by SHA256; kept in build-cache\getem so a rebuild works offline.
function Get-Pinned([string]$url, [string]$sha256, [string]$folder) {
    New-Item -ItemType Directory -Path $folder -Force | Out-Null
    $file = Join-Path $folder ($url.Substring($url.LastIndexOf('/') + 1))
    if (-not (Test-Path -LiteralPath $file)) {
        Step "Downloading $url"
        Invoke-WebRequest -Uri $url -OutFile "$file.part" -UseBasicParsing -Headers @{ 'User-Agent' = 'Icewolf-Build' }
        Move-Item -LiteralPath "$file.part" -Destination $file -Force
    }
    $got = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($got -ne $sha256.ToLowerInvariant()) {
        Remove-Item -LiteralPath $file -Force
        Fail "Checksum mismatch for $url - download deleted.`n        expected $sha256`n        got      $got"
    }
    return $file
}
# Every .exe/.dll/.pyd directly in $folder must be validly signed by $org (or by Microsoft for its C runtime).
function Assert-SignedBy([string]$folder, [string]$org, [string]$filter) {
    $bad = @()
    Get-ChildItem -LiteralPath $folder -File | Where-Object { $_.Name -match $filter } | ForEach-Object {
        $s = Get-AuthenticodeSignature -LiteralPath $_.FullName
        $ok = $s.Status -eq [System.Management.Automation.SignatureStatus]::Valid -and
              ((Test-Subject $s.SignerCertificate.Subject $org) -or
               (($_.Name -match $msRuntime) -and (Test-Subject $s.SignerCertificate.Subject 'Microsoft Corporation')))
        if (-not $ok) { $bad += "$($_.Name): $($s.Status) $(if ($s.SignerCertificate) { $s.SignerCertificate.Subject })" }
    }
    if ($bad.Count -gt 0) { Fail ("Signature check failed (expected '$org'):`n        " + ($bad -join "`n        ")) }
}

if ($WithGetem) {
    Step 'Building Getem (its own Python, packages, tools and interface)...'
    $getemSrc  = Join-Path $Root 'icewolf\getem'
    $getemTab  = Join-Path $Root 'icewolf\getem-tab'
    $getemOut  = Join-Path $Build 'getem-runtime'       # becomes getem.zip and the portable "getem" folder
    $getemDl   = if ($env:GETEM_DOWNLOADS) { $env:GETEM_DOWNLOADS } else { Join-Path $Root 'build-cache\getem' }

    # 1. Getem's embedded Python - the version and SHA256 pinned in Getem's build.py
    $buildPy = Get-Content -LiteralPath (Join-Path $getemSrc 'build.py') -Raw
    if ($buildPy -notmatch 'PYTHON_VERSION\s*=\s*"(\d+\.\d+\.\d+)"') { Fail 'PYTHON_VERSION not found in icewolf\getem\build.py' }
    $pyVer = $Matches[1]
    if ($buildPy -notmatch '(?s)PYTHON_ZIP\s*=\s*\(f?"[^"]+",\s*"([0-9a-f]{64})"\)') { Fail 'PYTHON_ZIP hash not found in icewolf\getem\build.py' }
    $pyZip = Get-Pinned "https://www.python.org/ftp/python/$pyVer/python-$pyVer-embed-amd64.zip" $Matches[1] $getemDl
    [IO.Compression.ZipFile]::ExtractToDirectory($pyZip, (Join-Path $getemOut 'python'))
    # python.org signs every program file of the embeddable package (vcruntime: Microsoft)
    Assert-SignedBy (Join-Path $getemOut 'python') 'Python Software Foundation' '\.(exe|dll|pyd)$'
    Step "Getem's Python ${pyVer}: checksum and signatures OK"

    # 2. Node.js builds Getem's interface (frontend). Use the installed one if it is new enough (Vite needs
    #    20.19+ or 22.12+), otherwise a pinned portable Node.js (checksum + OpenJS Foundation signature).
    $nodeOk = $false
    $nodeCmd = Get-Command node -ErrorAction SilentlyContinue
    if ($nodeCmd -and (Get-Command npm -ErrorAction SilentlyContinue)) {
        $nv = ((& node --version) -replace '^v', '').Split('.') | ForEach-Object { [int]$_ }
        $nodeOk = ($nv[0] -eq 20 -and $nv[1] -ge 19) -or ($nv[0] -eq 22 -and $nv[1] -ge 12) -or ($nv[0] -ge 23)
        Step "Node.js $(& node --version) found$(if (-not $nodeOk) { ' - too old for the interface build' })"
    }
    if (-not $nodeOk) {
        $nodeVer = 'v24.22.3'
        $nodeZip = Get-Pinned "https://nodejs.org/dist/$nodeVer/node-$nodeVer-win-x64.zip" 'e612af99f626ab415ea225af6bce5c971feb448cb5cae250bb1c3fa50c5f7d9f' $getemDl
        $nodeRoot = Join-Path $Build 'node'
        [IO.Compression.ZipFile]::ExtractToDirectory($nodeZip, $nodeRoot)
        $nodeDir = Join-Path $nodeRoot "node-$nodeVer-win-x64"
        Assert-SignedBy $nodeDir 'OpenJS Foundation' '^node\.exe$'
        $env:PATH = "$nodeDir;$env:PATH"
        Step "Using portable Node.js $nodeVer (checksum and signature OK)"
    }

    # 3. Packages (pip --require-hashes), Deno/Tor/wireproxy/ffmpeg, the interface and Getem's files
    # Error messages (stderr) go into build-log.txt too. In Windows PowerShell 5 a redirected stderr line
    # counts as an error record, so errors must not stop the script here; the exit code decides.
    $eap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    & (Join-Path $getemOut 'python\python.exe') (Join-Path $getemTab 'build_runtime.py') $getemSrc $getemTab $getemOut $getemDl 2>&1 |
        ForEach-Object { Write-Host "$_" }
    $rc = $LASTEXITCODE
    $ErrorActionPreference = $eap
    if ($rc -ne 0) { Fail "Building Getem failed (exit code $rc). See messages above." }
    Assert-SignedBy (Join-Path $getemOut '.tools') 'Deno Land Inc.' '^deno\.exe$'

    # 4. One package for the installer; its hash tells each user's Icewolf.exe when Getem changed
    $getemZip = Join-Path $Build 'getem.zip'
    Step 'Packing Getem...'
    New-ZipFromFolder $getemOut $getemZip
    $getemVersion = (Get-FileHash -LiteralPath $getemZip -Algorithm SHA256).Hash.Substring(0, 16).ToLowerInvariant()
    [IO.File]::WriteAllText((Join-Path $Build 'getem-version.txt'), $getemVersion)
    Step ("Getem package: {0:N0} MB, version {1}" -f ((Get-Item -LiteralPath $getemZip).Length / 1MB), $getemVersion)
} else {
    Step 'No Getem files in this project - building Icewolf without Getem.'
}


$main4 = @(($Version -split '-')[0].Split('.')) + @('0', '0', '0')
$ver4  = "$($main4[0]).$($main4[1]).$($main4[2]).$(($Version -split '-')[1])"
@"
using System.Reflection;
[assembly: AssemblyTitle("Icewolf Setup")]
[assembly: AssemblyDescription("Icewolf Setup")]
[assembly: AssemblyProduct("Icewolf")]
[assembly: AssemblyCompany("Icewolf Project")]
[assembly: AssemblyCopyright("Engine: LibreWolf (MPL 2.0)")]
[assembly: AssemblyVersion("$ver4")]
[assembly: AssemblyFileVersion("$ver4")]
[assembly: AssemblyInformationalVersion("$Version")]
namespace Icewolf.Setup { internal static class BuildInfo { public const string EngineVersion = "$Version"; } }
"@ | Set-Content -LiteralPath (Join-Path $Build 'Version.cs') -Encoding UTF8

# ------------------------------------------------------------ compile
Push-Location $Root
try {
    $base = @(
        '/nologo', '/target:winexe', '/platform:x64', '/optimize+', '/warn:4', '/utf8output',
        '/win32icon:build\icewolf.ico',
        "/lib:$wpf",
        '/r:System.dll', '/r:System.Core.dll', '/r:System.Xaml.dll',
        '/r:System.IO.Compression.dll', '/r:System.IO.Compression.FileSystem.dll', '/r:System.Web.Extensions.dll', '/r:System.Numerics.dll',
        '/r:WindowsBase.dll', '/r:PresentationCore.dll', '/r:PresentationFramework.dll',
        '/resource:build\icewolf.ico,icewolf.ico',
        '/resource:build\side.png,side.png',
        '/resource:setup\assets\logo512.png,logo512.png',
        '/resource:setup\assets\logo.svg,logo.svg',
        '/resource:setup\assets\wordmark.svg,wordmark.svg',
        '/resource:setup\icewolf-core.js,icewolf-core.js',
        '/resource:setup\librewolf-signing-key.asc,librewolf-signing-key.asc',
        '/resource:build\defaults.cfg,defaults.cfg',
        '/resource:build\librewolf.overrides.cfg,librewolf.overrides.cfg'   # written into the engine config by every program
    )
    if ($WithGetem) {
        $base += @('/resource:setup\getem-button.js,getem-button.js', '/resource:setup\getem-tab.js,getem-tab.js')
    }
    $common   = $base + @('/win32manifest:setup\app.manifest')
    $portable = $base + @('/win32manifest:setup\portable.manifest', '/define:PORTABLE')
    $sources = @('setup\IcewolfSetup.cs', 'setup\OpenPgp.cs', 'build\Version.cs')

    Step 'Compiling uninstaller / updater...'
    & $csc @common '/out:build\Icewolf-Uninstall.exe' @sources | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) { Fail "Compiling the uninstaller failed (exit code $LASTEXITCODE). See messages above." }

    if ($WithGetem) {
    Step 'Compiling Getem helper...'
    & $csc '/nologo' '/target:winexe' '/platform:x64' '/optimize+' '/utf8output' '/win32icon:setup\assets\getem.ico' `
        '/out:build\GetemHost.exe' 'setup\GetemHost.cs' | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) { Fail "Compiling the Getem helper failed (exit code $LASTEXITCODE). See messages above." }
    }

    # Installed version: Icewolf.exe in Program Files, started unelevated by the shortcuts. It sets up
    # each user's profile (and Getem's program files) itself - the setup no longer writes user folders.
    $layerRes = @(
        '/resource:build\userChrome.css,userChrome.css',
        '/resource:build\userContent.css,userContent.css'
    )
    # (Getem's package is not embedded here: the setup puts it into Program Files\Icewolf\getem-package)
    $launcherArgs = $base + $layerRes + @('/win32manifest:setup\portable.manifest', '/define:LAUNCHER')
    Step 'Compiling launcher (installed version)...'
    & $csc @launcherArgs '/out:build\Icewolf-Launcher.exe' @sources | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) { Fail "Compiling the launcher failed (exit code $LASTEXITCODE). See messages above." }

    $engineRes = @(
        '/resource:build\engine.zip,engine.zip',
        '/resource:build\policies.json,policies.json',
        '/resource:build\Icewolf-Uninstall.exe,Uninstaller.exe',
        '/resource:build\Icewolf-Launcher.exe,Launcher.exe'
    )
    $getemRes = @('/resource:build\getem.zip,getem.zip', '/resource:build\getem-version.txt,getem-version.txt',
                  '/resource:build\GetemHost.exe,GetemHost.exe')

    if (-not $WithGetem) {      # the Getem Edition only ships the Getem versions
    Step 'Compiling setup.exe (Icewolf)...'
    & $csc @common @engineRes "/out:dist\IcewolfSetup-$Version.exe" @sources | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) { Fail "Compiling the setup failed (exit code $LASTEXITCODE). See messages above." }
    }

    if ($WithGetem) {
    Step 'Compiling setup.exe (Icewolf with Getem)...'
    & $csc @common @engineRes @getemRes "/out:dist\IcewolfSetup-Getem-$Version.exe" @sources | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) { Fail "Compiling the setup with Getem failed (exit code $LASTEXITCODE). See messages above." }
    }

    Step 'Compiling portable launcher...'
    & $csc @portable '/out:build\Icewolf.exe' @sources | ForEach-Object { Write-Host $_ }
    if ($LASTEXITCODE -ne 0) { Fail "Compiling the portable launcher failed (exit code $LASTEXITCODE). See messages above." }
}
finally { Pop-Location }

# ------------------------------------------------------------ portable version
Step 'Assembling Icewolf Portable...'
$pRoot = Join-Path $Build 'portable'
$pd    = Join-Path $pRoot 'Icewolf'
$prof  = Join-Path $pd 'profile'
$icons = Join-Path $prof 'chrome\icons\default'
New-Item -ItemType Directory -Path $icons -Force | Out-Null
Copy-Item -LiteralPath $pkg -Destination (Join-Path $pd 'engine') -Recurse
Copy-Item -LiteralPath (Join-Path $Build 'Icewolf.exe')            -Destination $pd
Copy-Item -LiteralPath (Join-Path $Build 'policies.json')          -Destination (Join-Path $pd 'icewolf-policies.json')
# (Icewolf's locked settings go into the engine's librewolf.cfg via /brand-engine - a copy in the
#  profile folder was never read by the engine.)
Copy-Item -LiteralPath (Join-Path $Build 'userChrome.css')         -Destination (Join-Path $prof 'chrome')
Copy-Item -LiteralPath (Join-Path $Build 'userContent.css')        -Destination (Join-Path $prof 'chrome')
Copy-Item -LiteralPath (Join-Path $Build 'icewolf.ico')            -Destination (Join-Path $icons 'main-window.ico')
Copy-Item -LiteralPath (Join-Path $Build 'icewolf.ico')            -Destination (Join-Path $icons 'default.ico')
Set-Content -LiteralPath (Join-Path $pd 'engine-version.txt') -Value $Version -Encoding ASCII
Set-Content -LiteralPath (Join-Path $pd 'engine\icewolf-engine-version.txt') -Value $Version -Encoding ASCII
Copy-Item -LiteralPath (Join-Path $Root 'setup\README-Portable.txt') -Destination $pd

Step 'Branding the portable engine (program icon, program name, interface texts)...'
$brand = Start-Process -FilePath (Join-Path $pd 'Icewolf.exe') -ArgumentList '/brand-engine', ('"' + (Join-Path $pd 'engine') + '"') -Wait -PassThru
if ($brand.ExitCode -ne 0 -or -not (Test-Path -LiteralPath (Join-Path $pd 'engine\icewolf.exe'))) { Fail 'Branding the portable engine failed.' }
$brandLog = Join-Path $pd 'branding-log.txt'
if (Test-Path -LiteralPath $brandLog) {
    Get-Content -LiteralPath $brandLog | ForEach-Object { Write-Host "[branding] $_" }
    Remove-Item -LiteralPath $brandLog -Force      # contains paths of this PC - not shipped
}

function New-PortableZip([string]$name) {
    $zipPath = Join-Path $Dist $name
    New-ZipFromFolder $pRoot $zipPath
    $h = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash
    Set-Content -LiteralPath "$zipPath.sha256" -Value "$h  $name" -Encoding ASCII
    return $zipPath
}

if (-not $WithGetem) {
Step 'Packing Icewolf Portable...'
$pZip = New-PortableZip "IcewolfPortable-$Version.zip"
}

if ($WithGetem) {
Step 'Packing Icewolf Portable with Getem (Getem inside a tab + one-click button)...'
Copy-Item -LiteralPath $getemOut -Destination (Join-Path $pd 'getem') -Recurse
New-Item -ItemType Directory -Path (Join-Path $pd 'getem-host') -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $Build 'GetemHost.exe') -Destination (Join-Path $pd 'getem-host')
$gt = Start-Process -FilePath (Join-Path $pd 'Icewolf.exe') -ArgumentList '/install-getem-tab', ('"' + (Join-Path $pd 'engine') + '"') -Wait -PassThru
if ($gt.ExitCode -ne 0) { Fail 'Adding the Getem features to the portable engine failed.' }
if (Test-Path -LiteralPath $brandLog) {
    Get-Content -LiteralPath $brandLog | ForEach-Object { Write-Host "[branding] $_" }
    Remove-Item -LiteralPath $brandLog -Force
}
$pZipG = New-PortableZip "IcewolfPortable-Getem-$Version.zip"
}
# left over from older builds (the test fork is now the regular portable Getem version)
Get-ChildItem -LiteralPath $Dist -Filter 'IcewolfPortable-GetemTab-*' -ErrorAction SilentlyContinue | Remove-Item -Force

Remove-Item -LiteralPath $check -Recurse -Force
Remove-Item -LiteralPath $pRoot -Recurse -Force

if ($WithGetem) { $setups = @("IcewolfSetup-Getem-$Version.exe") } else { $setups = @("IcewolfSetup-$Version.exe") }
foreach ($f in $setups) {
    $o = Join-Path $Dist $f
    if (-not (Test-Path -LiteralPath $o -PathType Leaf)) { Fail "Expected output not found: $o" }
    $h = (Get-FileHash -LiteralPath $o -Algorithm SHA256).Hash
    Set-Content -LiteralPath "$o.sha256" -Value "$h  $f" -Encoding ASCII
}

if ($WithGetem) {   # remove plain versions left over from older builds
    foreach ($old in "IcewolfSetup-$Version.exe", "IcewolfPortable-$Version.zip") {
        foreach ($x in $old, "$old.sha256") {
            $f = Join-Path $Dist $x
            if (Test-Path -LiteralPath $f) { Remove-Item -LiteralPath $f -Force }
        }
    }
}

if ($env:GITHUB_OUTPUT) { Add-Content -LiteralPath $env:GITHUB_OUTPUT -Value "version=$Version" }

Write-Host ''
Write-Host '  Done - in the "dist" folder:' -ForegroundColor Green
if ($WithGetem) {
Write-Host "    IcewolfSetup-Getem-$Version.exe      installer with Getem"
Write-Host "    IcewolfPortable-Getem-$Version.zip   portable with Getem (in a tab + one-click button)"
} else {
Write-Host "    IcewolfSetup-$Version.exe            installer"
Write-Host "    IcewolfPortable-$Version.zip         portable"
}
Write-Host ''
try { Stop-Transcript | Out-Null } catch { }
exit 0
