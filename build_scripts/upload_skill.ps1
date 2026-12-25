#Requires -Version 7.0

# Packages the d3d12infodb agent skill and uploads it to the storage bucket
# Requires Node.js and same S3* environment variables as the database service (see "Running database service" in README.md)

$ErrorActionPreference = "Stop"

Push-Location $PSScriptRoot
try {
    if (-not (Test-Path "../source/db-server/node_modules/@aws-sdk/client-s3")) {
        throw "Database service dependencies are not installed. Run 'npm install' in source/db-server"
    }

    & ./package_skill.ps1

    node ../source/db-server/upload_skill.mjs ../package/skill/D3d12infoDB-skill.zip
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to upload the skill"
    }
}
finally {
    Pop-Location
}
