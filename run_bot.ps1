# ============================================================
# TRADING BOT - EJECUTOR AUTOMATICO
# ============================================================

$ProjectPath = "C:\Users\jmns2\trading-bot"
$PythonPath = "$ProjectPath\.venv\Scripts\python.exe"
$MainPath = "$ProjectPath\main.py"
$LogsPath = "$ProjectPath\logs"
$LogPath = "$LogsPath\runtime.log"

$TempOut = "$LogsPath\temp_stdout.txt"
$TempErr = "$LogsPath\temp_stderr.txt"

$MutexName = "Global\TradingBotPaperMutex"


# ============================================================
# UTF-8
# ============================================================

$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"


# ============================================================
# PREPARAR ENTORNO
# ============================================================

Set-Location $ProjectPath

New-Item -ItemType Directory -Path $LogsPath -Force | Out-Null


# ============================================================
# FUNCION DE LOG
# ============================================================

function Add-LogLine {

    param(
        [string]$Text
    )

    [System.IO.File]::AppendAllText(
        $LogPath,
        $Text + [Environment]::NewLine,
        $Utf8NoBom
    )
}


# ============================================================
# CANDADO GLOBAL
# ============================================================

$Mutex = New-Object System.Threading.Mutex(
    $false,
    $MutexName
)

$TieneBloqueo = $false


try {

    $TieneBloqueo = $Mutex.WaitOne(
        0,
        $false
    )

}
catch [System.Threading.AbandonedMutexException] {

    # Si una ejecucion anterior se cerro mal,
    # recuperamos el candado.

    $TieneBloqueo = $true
}


# ============================================================
# SI YA HAY OTRA INSTANCIA
# ============================================================

if (-not $TieneBloqueo) {

    $Fecha = Get-Date -Format "yyyy-MM-dd HH:mm:ss"

    Add-LogLine ""
    Add-LogLine "============================================================"
    Add-LogLine "EJECUCION OMITIDA: $Fecha"
    Add-LogLine "Motivo: otra instancia del bot ya esta ejecutandose."
    Add-LogLine "============================================================"

    $Mutex.Dispose()

    exit 0
}


# ============================================================
# EJECUCION PROTEGIDA
# ============================================================

try {

    Remove-Item $TempOut -ErrorAction SilentlyContinue
    Remove-Item $TempErr -ErrorAction SilentlyContinue


    # ========================================================
    # INICIO
    # ========================================================

    $FechaInicio = Get-Date -Format "yyyy-MM-dd HH:mm:ss"

    Add-LogLine ""
    Add-LogLine "============================================================"
    Add-LogLine "EJECUCION: $FechaInicio"
    Add-LogLine "============================================================"


    # ========================================================
    # EJECUTAR PYTHON
    # ========================================================

    $Parametros = @{
        FilePath               = $PythonPath
        ArgumentList           = @("-X", "utf8", $MainPath)
        WorkingDirectory       = $ProjectPath
        NoNewWindow            = $true
        Wait                   = $true
        PassThru               = $true
        RedirectStandardOutput = $TempOut
        RedirectStandardError  = $TempErr
    }


    $Proceso = Start-Process @Parametros

    $ExitCode = $Proceso.ExitCode


    # ========================================================
    # STDOUT
    # ========================================================

    if (Test-Path $TempOut) {

        $Contenido = [System.IO.File]::ReadAllText(
            $TempOut,
            [System.Text.Encoding]::UTF8
        )

        if ($Contenido) {

            [System.IO.File]::AppendAllText(
                $LogPath,
                $Contenido,
                $Utf8NoBom
            )
        }
    }


    # ========================================================
    # STDERR
    # ========================================================

    if (Test-Path $TempErr) {

        $Errores = [System.IO.File]::ReadAllText(
            $TempErr,
            [System.Text.Encoding]::UTF8
        )

        if ($Errores) {

            Add-LogLine ""
            Add-LogLine "---------------- ERRORES ----------------"

            [System.IO.File]::AppendAllText(
                $LogPath,
                $Errores,
                $Utf8NoBom
            )
        }
    }


    # ========================================================
    # FINAL
    # ========================================================

    $FechaFin = Get-Date -Format "yyyy-MM-dd HH:mm:ss"

    Add-LogLine ""
    Add-LogLine "CODIGO DE SALIDA: $ExitCode"
    Add-LogLine "FIN: $FechaFin"
    Add-LogLine "============================================================"

}
catch {

    $FechaError = Get-Date -Format "yyyy-MM-dd HH:mm:ss"

    Add-LogLine ""
    Add-LogLine "ERROR DEL EJECUTOR: $FechaError"
    Add-LogLine $_.Exception.Message
    Add-LogLine "============================================================"

}
finally {

    # Limpiar archivos temporales

    Remove-Item $TempOut -ErrorAction SilentlyContinue
    Remove-Item $TempErr -ErrorAction SilentlyContinue


    # Liberar el candado

    if ($TieneBloqueo) {

        $Mutex.ReleaseMutex()
    }

    $Mutex.Dispose()
}