#Requires -Version 7.0

# Webpack removes stale files from output folders (output.clean in the configs).
# It does so only after successful compilation, so failed build doesn't break currently hosted website
Push-Location $PSScriptRoot
try {
    npm run build
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to pack frontend"
    }
}
finally {
    Pop-Location
}
