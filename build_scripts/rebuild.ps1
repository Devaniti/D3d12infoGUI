#Requires -Version 7.0

Push-Location $PSScriptRoot
& ./clean.ps1
& ./build.ps1
Pop-Location
