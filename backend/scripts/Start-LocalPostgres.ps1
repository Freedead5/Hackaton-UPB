param(
    [string]$PgBin = (Join-Path $env:ProgramFiles 'PostgreSQL\17\bin')
)

$ErrorActionPreference = 'Stop'
$backend = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$envFile = Join-Path $backend '.env'
$dataRoot = Join-Path $env:LOCALAPPDATA 'SmartLockerBimodal'
$dataDir = Join-Path $dataRoot 'postgres'
$logFile = Join-Path $dataRoot 'postgres.log'
$port = 55432
$configMarker = '# Generado por Start-LocalPostgres.ps1'
$encoding = [Text.UTF8Encoding]::new($false)

foreach ($exe in @('initdb.exe', 'pg_ctl.exe', 'psql.exe', 'createdb.exe')) {
    if (-not (Test-Path -LiteralPath (Join-Path $PgBin $exe) -PathType Leaf)) {
        throw "No se encontró $exe. Indica la carpeta bin de PostgreSQL mediante -PgBin."
    }
}

if (Test-Path -LiteralPath $envFile) {
    $config = Get-Content -LiteralPath $envFile -Raw
    if (-not $config.StartsWith($configMarker) -or
        $config -notmatch '(?m)^SMARTLOCKER_DATABASE_URL=postgresql://smartlocker:([a-f0-9]{64})@127\.0\.0\.1:55432/smartlocker\r?$') {
        throw 'backend/.env ya contiene una configuración propia. Usa la instancia configurada allí.'
    }
    $password = $Matches[1]
} else {
    if (Test-Path -LiteralPath (Join-Path $dataDir 'PG_VERSION')) {
        throw 'Restablece el archivo backend/.env de la instancia existente antes de continuar.'
    }
    $password = [Guid]::NewGuid().ToString('N') + [Guid]::NewGuid().ToString('N')
    $appSecret = [Guid]::NewGuid().ToString('N') + [Guid]::NewGuid().ToString('N')
    $url = "postgresql://smartlocker:${password}@127.0.0.1:${port}/smartlocker"
    [IO.File]::WriteAllLines($envFile, @(
        $configMarker,
        "SMARTLOCKER_DATABASE_URL=$url",
        "SMARTLOCKER_SECRET=$appSecret"
    ), $encoding)
}

New-Item -ItemType Directory -Path $dataRoot -Force | Out-Null
if (-not (Test-Path -LiteralPath (Join-Path $dataDir 'PG_VERSION'))) {
    $passwordFile = [IO.Path]::GetTempFileName()
    try {
        [IO.File]::WriteAllText($passwordFile, $password, $encoding)
        & (Join-Path $PgBin 'initdb.exe') -D $dataDir -U smartlocker --auth=scram-sha-256 --encoding=UTF8 --locale=C --pwfile=$passwordFile
        if ($LASTEXITCODE -ne 0) { throw 'No se pudo inicializar PostgreSQL.' }
    } finally {
        Remove-Item -LiteralPath $passwordFile -Force
    }
}

$pgCtl = Join-Path $PgBin 'pg_ctl.exe'
& $pgCtl -D $dataDir status | Out-Null
if ($LASTEXITCODE -ne 0) {
    & $pgCtl -D $dataDir -l $logFile -o "-h 127.0.0.1 -p $port" -w -t 30 start
    if ($LASTEXITCODE -ne 0) { throw "No se pudo iniciar PostgreSQL. Revisa $logFile." }
}

$previousPassword = $env:PGPASSWORD
try {
    $env:PGPASSWORD = $password
    $databaseExists = & (Join-Path $PgBin 'psql.exe') -h 127.0.0.1 -p $port -U smartlocker -d postgres -w -X -At -c "SELECT 1 FROM pg_database WHERE datname = 'smartlocker';"
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo conectar a la instancia local de SmartLocker.' }
    if ($databaseExists -ne '1') {
        & (Join-Path $PgBin 'createdb.exe') -h 127.0.0.1 -p $port -U smartlocker -w smartlocker
        if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear la base smartlocker.' }
    }
} finally {
    $env:PGPASSWORD = $previousPassword
}

Write-Output "PostgreSQL listo en 127.0.0.1:$port. Base: smartlocker."
