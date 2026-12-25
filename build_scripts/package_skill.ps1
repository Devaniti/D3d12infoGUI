#Requires -Version 7.0

# Packages the d3d12infodb agent skill into an archive, hosted at https://d3d12infodbstorage.boolka.dev/D3d12infoDB-skill.zip
# Use upload_skill.ps1 to package and upload it

$ErrorActionPreference = "Stop"

Push-Location $PSScriptRoot
try {
    # Skill names must be lowercase and match the folder name
    $SkillName = "d3d12infodb"
    $SkillSource = (Resolve-Path "../plugins/d3d12infodb/skills/$SkillName").Path
    $LicenseFile = (Resolve-Path "../LICENSE").Path

    $PackageFolder = Join-Path -Path (Resolve-Path "..").Path -ChildPath "package/skill"
    $SkillDestination = Join-Path -Path $PackageFolder -ChildPath $SkillName
    $ZipFile = Join-Path -Path $PackageFolder -ChildPath "D3d12infoDB-skill.zip"

    if (Test-Path $PackageFolder) {
        Remove-Item -LiteralPath $PackageFolder -Force -Recurse
    }
    New-Item -ItemType Directory -Path $SkillDestination | Out-Null

    # Relative path (with / separators) -> source file
    $Files = @{ "LICENSE" = $LicenseFile }
    Get-ChildItem -LiteralPath $SkillSource -Recurse -File |
        Where-Object { $_.FullName -notmatch '[\\/]__pycache__[\\/]' } |
        ForEach-Object { $Files[$_.FullName.Substring($SkillSource.Length + 1).Replace('\', '/')] = $_.FullName }

    $Utf8 = New-Object System.Text.UTF8Encoding($false, $true)
    foreach ($RelativePath in $Files.Keys) {
        $Destination = Join-Path -Path $SkillDestination -ChildPath $RelativePath
        New-Item -ItemType Directory -Force -Path (Split-Path $Destination) | Out-Null

        # All skill files are text. Git may check them out with CRLF, which breaks Python shebangs on Linux
        $Text = [System.IO.File]::ReadAllText($Files[$RelativePath], $Utf8).Replace("`r`n", "`n")
        [System.IO.File]::WriteAllText($Destination, $Text, $Utf8)
    }

    Compress-Archive -Path $SkillDestination -DestinationPath $ZipFile

    Write-Output "Packaged $($Files.Count) files to $ZipFile"
}
finally {
    Pop-Location
}
