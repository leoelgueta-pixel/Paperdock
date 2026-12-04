$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$ReleaseDir = Join-Path $ProjectRoot "release_paperdock"
$WorkerBinDir = Join-Path $ReleaseDir "bin"
$StagingRoot = Join-Path $ProjectRoot "build_pyinstaller"
$StagingDist = Join-Path $StagingRoot "dist"
$StagingWork = Join-Path $StagingRoot "work"
$IconPath = Join-Path $ProjectRoot "build\paperdock.ico"
$CertExportPath = Join-Path $ProjectRoot "build\PaperDock_Cert.cer"
$InstallerScript = Join-Path $ProjectRoot "build\paperdock_installer.iss"
$InstallerExe = Join-Path $ProjectRoot "installer_output\PaperDock_Setup_v1.0.0.exe"
$KitDir = Join-Path $ProjectRoot "kit_instalacion"
$KitZipPath = Join-Path $ProjectRoot "installer_output\PaperDock_Kit_Instalacion.zip"

function Invoke-CodeSign {
    param(
        [Parameter(Mandatory)][string]$FilePath,
        [Parameter(Mandatory)][System.Security.Cryptography.X509Certificates.X509Certificate2]$Certificate
    )
    $sig = Set-AuthenticodeSignature -FilePath $FilePath -Certificate $Certificate -HashAlgorithm SHA256
    if (-not $sig -or -not $sig.SignerCertificate -or $sig.Status -eq "NotSigned" -or $sig.Status -eq "HashMismatch") {
        throw "Error al firmar '$FilePath': $($sig.Status) - $($sig.StatusMessage)"
    }
    Write-Host "  Firmado: $FilePath (Estado: $($sig.Status), Huella: $($sig.SignerCertificate.Thumbprint))" -ForegroundColor Gray
}

# Localizar dotnet CLI
$DotnetCmd = Get-Command dotnet -ErrorAction SilentlyContinue
if ($DotnetCmd) {
    $DotnetExe = $DotnetCmd.Source
} else {
    $LocalDotnet = Join-Path $env:LOCALAPPDATA "Microsoft\dotnet\dotnet.exe"
    if (Test-Path $LocalDotnet) {
        $DotnetExe = $LocalDotnet
    } else {
        throw "No se encontró el SDK de .NET 8 (dotnet.exe)."
    }
}

# Localizar Python del entorno virtual
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (Test-Path $VenvPython) {
    $PythonExe = $VenvPython
} else {
    $PythonCmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $PythonCmd) {
        throw "No se encontró Python 3.12 ni .venv\Scripts\python.exe."
    }
    $PythonExe = $PythonCmd.Source
}

# Localizar Inno Setup 6 (ISCC.exe)
$IsccCandidates = @(
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
    "C:\Program Files\Inno Setup 6\ISCC.exe"
)
$IsccExe = $IsccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $IsccExe) {
    $IsccCmd = Get-Command iscc -ErrorAction SilentlyContinue
    if ($IsccCmd) {
        $IsccExe = $IsccCmd.Source
    }
}
if (-not $IsccExe) {
    throw "No se encontró Inno Setup 6 (ISCC.exe)."
}

if (-not (Test-Path $IconPath)) {
    Write-Host "=== Generando icono build\paperdock.ico ===" -ForegroundColor Cyan
    & $PythonExe (Join-Path $ProjectRoot "build\generar_icono.py")
    if ($LASTEXITCODE -ne 0) {
        throw "Error al generar paperdock.ico (código $LASTEXITCODE)."
    }
}

Write-Host "=== Limpiando compilaciones anteriores ===" -ForegroundColor Cyan
if (Test-Path $ReleaseDir) {
    Remove-Item -Recurse -Force $ReleaseDir
}
if (Test-Path $StagingRoot) {
    Remove-Item -Recurse -Force $StagingRoot
}
New-Item -ItemType Directory -Force -Path $ReleaseDir | Out-Null

Write-Host "=== Compilando scan_worker (.NET 8 win-x64 self-contained) ===" -ForegroundColor Cyan
& $DotnetExe publish (Join-Path $ProjectRoot "scan_worker\scan_worker.csproj") `
    -c Release `
    -r win-x64 `
    --self-contained true `
    -o $WorkerBinDir

if ($LASTEXITCODE -ne 0) {
    throw "Error al compilar scan_worker (código $LASTEXITCODE)."
}

Write-Host "=== Empaquetando PaperDock con PyInstaller ===" -ForegroundColor Cyan
& $PythonExe -m PyInstaller `
    --noconfirm `
    --clean `
    --onedir `
    --windowed `
    --name PaperDock `
    --icon $IconPath `
    --paths (Join-Path $ProjectRoot "app_ui") `
    --collect-all rapidocr_onnxruntime `
    --collect-all qtawesome `
    --distpath $StagingDist `
    --workpath $StagingWork `
    --specpath $StagingRoot `
    (Join-Path $ProjectRoot "app_ui\main.py")

if ($LASTEXITCODE -ne 0) {
    throw "Error al ejecutar PyInstaller (código $LASTEXITCODE)."
}

$BundleDir = Join-Path $StagingDist "PaperDock"
if (-not (Test-Path (Join-Path $BundleDir "PaperDock.exe"))) {
    throw "No se generó PaperDock.exe en $BundleDir."
}

Write-Host "=== Ensamblando release_paperdock/ ===" -ForegroundColor Cyan
Get-ChildItem -Path $BundleDir -Force | ForEach-Object {
    Move-Item -Path $_.FullName -Destination $ReleaseDir -Force
}
Copy-Item -Path $IconPath -Destination (Join-Path $ReleaseDir "paperdock.ico") -Force

Remove-Item -Recurse -Force $StagingRoot

$FinalExe = Join-Path $ReleaseDir "PaperDock.exe"
$FinalWorker = Join-Path $WorkerBinDir "scan_worker.exe"
$FinalIcon = Join-Path $ReleaseDir "paperdock.ico"
if (-not (Test-Path $FinalExe) -or -not (Test-Path $FinalWorker) -or -not (Test-Path $FinalIcon)) {
    throw "Faltan artefactos finales en $ReleaseDir."
}

Write-Host "=== Configurando certificado de firma de código (CN=PaperDock Local) ===" -ForegroundColor Cyan
$CodeSignCert = Get-ChildItem "Cert:\CurrentUser\My" -CodeSigningCert |
    Where-Object { $_.Subject -eq "CN=PaperDock Local" -and $_.NotAfter -gt (Get-Date) -and $_.HasPrivateKey } |
    Sort-Object NotAfter -Descending |
    Select-Object -First 1

if (-not $CodeSignCert) {
    Write-Host "  No se encontró certificado vigente; generando uno nuevo..." -ForegroundColor Yellow
    $CodeSignCert = New-SelfSignedCertificate `
        -Type CodeSigningCert `
        -Subject "CN=PaperDock Local" `
        -CertStoreLocation "Cert:\CurrentUser\My" `
        -NotAfter (Get-Date).AddYears(5)
}

Export-Certificate -Cert $CodeSignCert -FilePath $CertExportPath -Force | Out-Null
Write-Host "  Certificado público exportado en: $CertExportPath" -ForegroundColor Gray

Write-Host "=== Firmando ejecutables de release_paperdock/ ===" -ForegroundColor Cyan
Invoke-CodeSign -FilePath $FinalExe -Certificate $CodeSignCert
Invoke-CodeSign -FilePath $FinalWorker -Certificate $CodeSignCert

Write-Host "=== Validando firma digital antes de generar instalador ===" -ForegroundColor Cyan
$WorkerSigCheck = Get-AuthenticodeSignature $FinalWorker
if (-not $WorkerSigCheck -or -not $WorkerSigCheck.SignerCertificate) {
    throw "Validación fallida: '$FinalWorker' quedó sin firmar (SignerCertificate es nulo)."
}
$ExeSigCheck = Get-AuthenticodeSignature $FinalExe
if (-not $ExeSigCheck -or -not $ExeSigCheck.SignerCertificate) {
    throw "Validación fallida: '$FinalExe' quedó sin firmar (SignerCertificate es nulo)."
}
Write-Host "  Validación OK: scan_worker.exe y PaperDock.exe firmados por $($WorkerSigCheck.SignerCertificate.Subject)" -ForegroundColor Gray

Write-Host "=== Generando instalador con Inno Setup 6 ===" -ForegroundColor Cyan
& $IsccExe $InstallerScript
if ($LASTEXITCODE -ne 0) {
    throw "Error al compilar el instalador con Inno Setup (código $LASTEXITCODE)."
}

if (-not (Test-Path $InstallerExe)) {
    throw "No se generó el instalador esperado en $InstallerExe."
}

Write-Host "=== Firmando instalador final ===" -ForegroundColor Cyan
Invoke-CodeSign -FilePath $InstallerExe -Certificate $CodeSignCert
$InstallerSigCheck = Get-AuthenticodeSignature $InstallerExe
if (-not $InstallerSigCheck -or -not $InstallerSigCheck.SignerCertificate) {
    throw "Validación fallida: '$InstallerExe' quedó sin firmar (SignerCertificate es nulo)."
}

Write-Host "=== Actualizando kit_instalacion/ y generando ZIP portable ===" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $KitDir | Out-Null
Copy-Item -Path $InstallerExe -Destination (Join-Path $KitDir "PaperDock_Setup_v1.0.0.exe") -Force
Copy-Item -Path $CertExportPath -Destination (Join-Path $KitDir "PaperDock_Cert.cer") -Force

$BatPath = Join-Path $KitDir "Instalar_PaperDock.bat"
$BatContent = @"
@echo off
cd /d "%~dp0"

echo Desbloqueando archivos de PaperDock...
powershell -NoProfile -Command "Get-ChildItem -File | Unblock-File -ErrorAction SilentlyContinue"

echo Registrando certificado de confianza en el usuario actual...
certutil -user -addstore "Root" "PaperDock_Cert.cer"

echo Iniciando instalador de PaperDock...
start "" "PaperDock_Setup_v1.0.0.exe"
"@ -replace "`r?`n", "`r`n"
[System.IO.File]::WriteAllText($BatPath, $BatContent, [System.Text.UTF8Encoding]::new($false))

$ReadmePath = Join-Path $KitDir "LEEME.txt"
$ReadmeContent = @"
=== GUIA DE INSTALACION RAPIDA - PAPERDOCK (100% OFFLINE) ===

Paso 1: Extraer todo el contenido de este archivo ZIP en una carpeta local (por ejemplo en el Escritorio).
Paso 2: Hacer doble clic en Instalar_PaperDock.bat (este script desbloquea los archivos, instala el certificado local de confianza y abre el asistente sin avisos de Windows).
Paso 3: Completar el asistente y abrir PaperDock desde el Escritorio o Menú Inicio.
Paso 4: Para agregar un escáner en red local, hacer clic en el ícono de engranaje (Gestionar Escáneres), ingresar la IP del multifuncional y pulsar Probar y Agregar.
"@ -replace "`r?`n", "`r`n"
[System.IO.File]::WriteAllText($ReadmePath, $ReadmeContent, [System.Text.UTF8Encoding]::new($false))

Compress-Archive -Path (Join-Path $KitDir "*") -DestinationPath $KitZipPath -Force
if (-not (Test-Path $KitZipPath)) {
    throw "No se generó el paquete comprimido esperado en $KitZipPath."
}

Write-Host "Empaquetado, firma digital y kit portable completados con éxito:" -ForegroundColor Green
Write-Host "  - $FinalExe"
Write-Host "  - $FinalWorker"
Write-Host "  - $FinalIcon"
Write-Host "  - $CertExportPath"
Write-Host "  - $InstallerExe"
Write-Host "  - $KitDir"
Write-Host "  - $KitZipPath"
