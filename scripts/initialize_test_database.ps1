$ErrorActionPreference = 'Stop'

if (-not $env:TEST_DATABASE_PATH) {
    throw 'Set TEST_DATABASE_PATH to a dedicated SQLite test file before initializing it.'
}

$projectRoot = Split-Path -Parent $PSScriptRoot
$testPath = [System.IO.Path]::GetFullPath($env:TEST_DATABASE_PATH)
$appPath = [System.IO.Path]::GetFullPath((Join-Path $projectRoot 'instance\smart_job_portal.sqlite3'))
if ($testPath -ieq $appPath) {
    throw 'Refusing to initialize the application SQLite database as the test database.'
}

Push-Location $projectRoot
try {
    python .\scripts\initialize_database.py --test
    if ($LASTEXITCODE -ne 0) {
        throw "SQLite test schema initialization failed with exit code $LASTEXITCODE."
    }
} finally {
    Pop-Location
}
