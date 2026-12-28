# Builds the LoxBerry plugin ZIP: PNG icons, LF line endings, unix permissions
# build.ps1        -> release: writes release.cfg and prerelease.cfg
# build.ps1 -Beta  -> beta: writes only prerelease.cfg, normal users keep the last release
#                     (plain version numbers only: LoxBerry 3 cannot compare "-beta" suffixes)
param([switch]$Beta)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

# --- PNG icons (simple car + lightning, mirrors icon.svg)
foreach ($size in 64, 128, 256, 512) {
    $bmp = New-Object System.Drawing.Bitmap $size, $size
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = 'AntiAlias'
    $g.ScaleTransform($size / 512.0, $size / 512.0)
    $navy = [System.Drawing.ColorTranslator]::FromHtml('#1f3a5f')
    $green = [System.Drawing.ColorTranslator]::FromHtml('#6dac20')
    $bg = New-Object System.Drawing.Drawing2D.GraphicsPath
    $r = 96
    $bg.AddArc(0, 0, 2 * $r, 2 * $r, 180, 90); $bg.AddArc(512 - 2 * $r, 0, 2 * $r, 2 * $r, 270, 90)
    $bg.AddArc(512 - 2 * $r, 512 - 2 * $r, 2 * $r, 2 * $r, 0, 90); $bg.AddArc(0, 512 - 2 * $r, 2 * $r, 2 * $r, 90, 90)
    $bg.CloseFigure()
    $g.FillPath((New-Object System.Drawing.SolidBrush $navy), $bg)
    $white = [System.Drawing.Brushes]::White
    $body = [System.Drawing.Point[]]@((New-Object System.Drawing.Point 96, 300), (New-Object System.Drawing.Point 132, 200),
        (New-Object System.Drawing.Point 380, 200), (New-Object System.Drawing.Point 416, 300),
        (New-Object System.Drawing.Point 432, 372), (New-Object System.Drawing.Point 80, 372))
    $g.FillPolygon($white, $body)
    $win = [System.Drawing.Point[]]@((New-Object System.Drawing.Point 138, 296), (New-Object System.Drawing.Point 164, 222),
        (New-Object System.Drawing.Point 348, 222), (New-Object System.Drawing.Point 374, 296))
    $g.FillPolygon((New-Object System.Drawing.SolidBrush $navy), $win)
    $pen = New-Object System.Drawing.Pen $navy, 14
    foreach ($cx in 156, 356) { $g.FillEllipse($white, $cx - 36, 336, 72, 72); $g.DrawEllipse($pen, $cx - 36, 336, 72, 72) }
    $bolt = [System.Drawing.Point[]]@((New-Object System.Drawing.Point 268, 100), (New-Object System.Drawing.Point 222, 170),
        (New-Object System.Drawing.Point 256, 170), (New-Object System.Drawing.Point 240, 230), (New-Object System.Drawing.Point 296, 150),
        (New-Object System.Drawing.Point 262, 150), (New-Object System.Drawing.Point 282, 100))
    $g.FillPolygon((New-Object System.Drawing.SolidBrush $green), $bolt)
    $g.Dispose()
    $bmp.Save((Join-Path $root "icons\icon_$size.png"), [System.Drawing.Imaging.ImageFormat]::Png)
    $bmp.Dispose()
}

# --- version from plugin.cfg
$version = (Select-String -Path plugin.cfg -Pattern '^VERSION=(.+)$').Matches[0].Groups[1].Value.Trim()
$dist = Join-Path $root 'dist'
New-Item -ItemType Directory -Force $dist | Out-Null
$zipPath = Join-Path $dist "loxberry-stellantis-$version.zip"
if (Test-Path $zipPath) { Remove-Item $zipPath -Force }

$include = @('plugin.cfg', 'LICENSE', 'README.md', 'preupgrade.sh', 'postinstall.sh', 'postupgrade.sh',
             'bin', 'config', 'cron', 'daemon', 'dpkg', 'icons', 'templates', 'uninstall', 'webfrontend')
$textExt = @('.cfg', '.sh', '.py', '.php', '.json', '.md', '.svg', '.html', '.js', '')
$execNames = @('preupgrade.sh', 'postinstall.sh', 'postupgrade.sh', 'stellantis.sh', 'stellantis.py', 'daemon', 'cron.01min', 'uninstall')

$zip = [System.IO.Compression.ZipFile]::Open($zipPath, 'Create')
try {
    foreach ($item in $include) {
        $files = if ((Get-Item $item).PSIsContainer) { Get-ChildItem $item -Recurse -File } else { Get-Item $item }
        foreach ($f in $files) {
            if ($f.FullName -match '__pycache__') { continue }
            $rel = $f.FullName.Substring($root.Length + 1).Replace('\', '/')
            $entry = $zip.CreateEntry($rel, 'Optimal')
            $mode = if ($execNames -contains $f.Name) { 0x81ED } else { 0x81A4 }   # 0100755 / 0100644
            $entry.ExternalAttributes = $mode -shl 16
            $bytes = [System.IO.File]::ReadAllBytes($f.FullName)
            if ($textExt -contains $f.Extension.ToLower()) {
                $txt = [System.Text.Encoding]::UTF8.GetString($bytes).Replace("`r`n", "`n")
                if ($txt.Length -gt 0 -and $txt[0] -eq [char]0xFEFF) { $txt = $txt.Substring(1) }
                $bytes = (New-Object System.Text.UTF8Encoding $false).GetBytes($txt)
            }
            $s = $entry.Open(); $s.Write($bytes, 0, $bytes.Length); $s.Close()
        }
    }
} finally { $zip.Dispose() }

# --- mark all entries as "made by Unix" so Linux unzip applies the 0755/0644 modes
#     (.NET writes "made by DOS", then the unix permission bits are ignored)
$b = [IO.File]::ReadAllBytes($zipPath)
$eocd = -1
for ($i = $b.Length - 22; $i -ge 0; $i--) {
    if ($b[$i] -eq 0x50 -and $b[$i + 1] -eq 0x4b -and $b[$i + 2] -eq 5 -and $b[$i + 3] -eq 6) { $eocd = $i; break }
}
if ($eocd -lt 0) { throw "End of central directory not found" }
$count = [BitConverter]::ToUInt16($b, $eocd + 10)
$p = [BitConverter]::ToUInt32($b, $eocd + 16)
for ($k = 0; $k -lt $count; $k++) {
    if ([BitConverter]::ToUInt32($b, $p) -ne 0x02014b50) { throw "Bad central directory entry $k" }
    $b[$p + 4] = 20      # spec version 2.0
    $b[$p + 5] = 3       # host OS: Unix
    $p += 46 + [BitConverter]::ToUInt16($b, $p + 28) + [BitConverter]::ToUInt16($b, $p + 30) + [BitConverter]::ToUInt16($b, $p + 32)
}
[IO.File]::WriteAllBytes($zipPath, $b)
# --- release.cfg for the LoxBerry online update (read from GitHub via RELEASECFG in plugin.cfg)
#     points to the ZIP attached to the GitHub release v<version>; commit it together with the release
$repo = 'https://github.com/alealdata/LoxBerry-Plugin-Stellantis'
$rel = "[AUTOUPDATE]`n# LoxBerry online update - written by build.ps1, do not edit by hand`n" +
       "VERSION=$version`nARCHIVEURL=$repo/releases/download/v$version/loxberry-stellantis-$version.zip`n" +
       "INFOURL=$repo/releases/tag/v$version`n"
$cfgs = if ($Beta) { @('prerelease.cfg') } else { @('release.cfg', 'prerelease.cfg') }
foreach ($c in $cfgs) { [IO.File]::WriteAllText((Join-Path $root $c), $rel, (New-Object System.Text.UTF8Encoding $false)) }
Write-Output "Built $zipPath ($(if ($Beta) { 'beta' } else { 'release' }): $($cfgs -join ', '))"
