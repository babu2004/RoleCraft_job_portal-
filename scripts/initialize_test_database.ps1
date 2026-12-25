$ErrorActionPreference = 'Stop'

$expectedDatabase = 'smart_job_portal_test'
$testDatabase = $env:TEST_DB_NAME
if (-not $testDatabase) {
    throw 'Set TEST_DB_NAME to smart_job_portal_test before running this script.'
}
if ($testDatabase -cne $expectedDatabase) {
    throw "Refusing to import schema into '$testDatabase'. Expected '$expectedDatabase'."
}
if ($env:DB_NAME -and $testDatabase -ieq $env:DB_NAME) {
    throw 'Refusing to initialize the application database as a test database.'
}

$mysqlCommand = Get-Command mysql -ErrorAction SilentlyContinue
if ($mysqlCommand) {
    $mysqlPath = $mysqlCommand.Source
} else {
    $mysqlPath = Join-Path $env:ProgramFiles 'MySQL\MySQL Server 8.0\bin\mysql.exe'
    if (-not (Test-Path -LiteralPath $mysqlPath -PathType Leaf)) {
        throw 'mysql was not found on PATH or in the standard MySQL Server 8.0 install directory.'
    }
}
$schemaPath = Join-Path $PSScriptRoot '..\schema.sql'
if (-not (Test-Path -LiteralPath $schemaPath -PathType Leaf)) {
    throw "Schema file not found: $schemaPath"
}

# Omit only schema.sql's hard-coded database creation and selection commands.
$schemaLines = Get-Content -LiteralPath $schemaPath | Where-Object {
    $_ -notmatch '^\s*CREATE DATABASE IF NOT EXISTS smart_job_portal\b' -and
    $_ -notmatch '^\s*USE\s+smart_job_portal\s*;'
}
$sql = "USE $expectedDatabase;`n" + ($schemaLines -join "`n") + "`nSHOW TABLES;`n"

$hostName = if ($env:TEST_DB_HOST) { $env:TEST_DB_HOST } else { '127.0.0.1' }
$port = if ($env:TEST_DB_PORT) { $env:TEST_DB_PORT } else { '3306' }
$userName = if ($env:TEST_DB_USER) { $env:TEST_DB_USER } else { 'root' }

$tables = @($sql | & $mysqlPath "--host=$hostName" "--port=$port" "--user=$userName" --password --batch --skip-column-names)
if ($LASTEXITCODE -ne 0) {
    throw "MySQL schema import failed with exit code $LASTEXITCODE."
}

$expectedTables = @(
    'applications', 'companies', 'external_job_sync', 'external_jobs',
    'jobs', 'jobseeker_profiles', 'users'
)
$missingTables = @($expectedTables | Where-Object { $_ -notin $tables })
if ($missingTables.Count -gt 0) {
    throw "Test schema is incomplete. Missing tables: $($missingTables -join ', ')"
}

Write-Output "Verified tables in $expectedDatabase`:"
$expectedTables | ForEach-Object { Write-Output "  $_" }
