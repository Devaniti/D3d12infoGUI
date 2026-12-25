#Requires -Version 7.0

Push-Location $PSScriptRoot
cmake -S ../source -B ../build/
Pop-Location
