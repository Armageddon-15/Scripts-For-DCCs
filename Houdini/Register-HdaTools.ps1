[CmdletBinding()]
param(
    [string]$PreferencesDirectory
)

$ErrorActionPreference = 'Stop'
$toolsDirectory = Join-Path $PSScriptRoot 'HdaTools'
if (-not (Test-Path -LiteralPath (Join-Path $toolsDirectory 'otls') -PathType Container)) {
    throw "HDA directory not found: $toolsDirectory\otls"
}

$houdiniPath = (Get-Item -LiteralPath $toolsDirectory).FullName.Replace('\', '/')
$packageJson = @{ env = @(@{ HOUDINI_PATH = $houdiniPath }) } | ConvertTo-Json -Depth 4

function Get-HoudiniPreferencesDirectory([string]$VersionText) {
    $requested = [version]$VersionText
    $install = Get-ItemProperty -Path 'HKLM:\SOFTWARE\Side Effects Software\Houdini *' |
        Where-Object { $_.Version -match '^\d+\.\d+\.\d+$' } |
        Where-Object {
            $version = [version]$_.Version
            $version.Major -eq $requested.Major -and $version.Minor -eq $requested.Minor -and
                ($requested.Build -lt 0 -or $version.Build -eq $requested.Build) -and
                (Test-Path -LiteralPath (Join-Path $_.InstallPath 'bin\hython.exe') -PathType Leaf)
        } |
        Sort-Object { [version]$_.Version } -Descending |
        Select-Object -First 1
    if (-not $install) { throw "No installed Houdini build matches $VersionText." }

    $hython = Join-Path $install.InstallPath 'bin\hython.exe'
    $result = & $hython -c "import hou, json; print('HDA_PREFS=' + json.dumps(hou.homeHoudiniDirectory()))"
    $line = $result | Where-Object { $_ -like 'HDA_PREFS=*' } | Select-Object -Last 1
    if ($LASTEXITCODE -ne 0 -or -not $line) {
        throw "Could not query the Houdini preferences directory using $hython."
    }
    $directory = $line.Substring('HDA_PREFS='.Length) | ConvertFrom-Json
    Write-Host "Houdini $($install.Version): $directory"
    return $directory
}

if ($PreferencesDirectory) {
    $directories = @($PreferencesDirectory)
} else {
    $versionFile = Join-Path $PSScriptRoot 'InstallVersion.txt'
    $entries = Get-Content -LiteralPath $versionFile -Encoding UTF8 | ForEach-Object { $_.Trim() } |
        Where-Object { $_ } | Select-Object -Unique
    if (-not $entries) { throw "No Houdini versions listed in $versionFile." }
    $directories = foreach ($entry in $entries) {
        $versionText, $customDirectory = $entry -split '\s+', 2
        if ($versionText -notmatch '^\d+\.\d+(\.\d+)?$') {
            throw "Invalid Houdini version in InstallVersion.txt: $versionText (expected major.minor or major.minor.build)"
        }
        if (-not $customDirectory) {
            Get-HoudiniPreferencesDirectory $versionText
            continue
        }

        if ($customDirectory -match '^"(.*)"$') { $customDirectory = $Matches[1] }
        if ([string]::IsNullOrWhiteSpace($customDirectory)) {
            throw "Empty custom preferences directory for Houdini $versionText."
        }
        Write-Host "Houdini ${versionText} (custom): $customDirectory"
        $customDirectory
    }
}

foreach ($directory in ($directories | Select-Object -Unique)) {
    $packagesDirectory = Join-Path $directory 'packages'
    $packagePath = Join-Path $packagesDirectory 'scripts_for_dccs_hda_tools.json'
    if ((Test-Path -LiteralPath $packagePath -PathType Leaf) -and
        ([IO.File]::ReadAllText($packagePath).Trim() -eq $packageJson.Trim())) {
        Write-Output "Already registered in $packagePath"
        continue
    }

    [IO.Directory]::CreateDirectory($packagesDirectory) | Out-Null
    $tempFile = Join-Path $packagesDirectory ([IO.Path]::GetRandomFileName())
    try {
        [IO.File]::WriteAllText($tempFile, $packageJson, [Text.UTF8Encoding]::new($false))
        if ([IO.File]::Exists($packagePath)) {
            [IO.File]::Replace($tempFile, $packagePath, [System.Management.Automation.Language.NullString]::Value)
        } else {
            [IO.File]::Move($tempFile, $packagePath)
        }
    } finally {
        if ([IO.File]::Exists($tempFile)) { [IO.File]::Delete($tempFile) }
    }
    Write-Output "Registered $houdiniPath/otls in $packagePath"
}
