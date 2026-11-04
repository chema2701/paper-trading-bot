# Function definitions only; dot-sourcing does not start the bot.
function ConvertTo-CandidateArgument {
    param([AllowEmptyString()][string]$Value)
    $b = New-Object System.Text.StringBuilder
    [void]$b.Append('"')
    $slashes = 0
    foreach ($c in $Value.ToCharArray()) {
        if ($c -eq '\') { $slashes++; continue }
        if ($c -eq '"') {
            [void]$b.Append(('\' * (2 * $slashes + 1)))
        } else {
            [void]$b.Append(('\' * $slashes))
        }
        [void]$b.Append($c)
        $slashes = 0
    }
    [void]$b.Append(('\' * (2 * $slashes)))
    [void]$b.Append('"')
    return $b.ToString()
}

function Get-CandidateConfiguration {
    param([string]$Root)
    $full = [IO.Path]::GetFullPath($Root).TrimEnd('\')
    $manifest = Join-Path $full 'runtime-manifest.json'
    $m = [IO.File]::ReadAllText($manifest, [Text.Encoding]::UTF8) | ConvertFrom-Json
    if ($m.format -ne 1 -or $full -ine [IO.Path]::GetFullPath($m.planned_root).TrimEnd('\')) {
        throw 'Candidate root differs from its approved manifest.'
    }
    if (-not [IO.File]::Exists($m.interpreter.executable)) { throw 'Pinned Python is missing.' }
    return [pscustomobject]@{
        ProjectPath=$full; PythonPath=$m.interpreter.executable
        MainPath=(Join-Path $full 'main.py')
        PreflightPath=(Join-Path $full 'deployment\preflight.py')
        ManifestPath=$manifest; BindingPath=(Join-Path $full 'candidate-activation.json')
        LogsPath=(Join-Path $full 'logs'); LogPath=(Join-Path $full 'logs\runtime.log')
        MutexName='Global\TradingBotPaperMutex'
    }
}

function Invoke-CandidateProcess {
    param($Config, [string[]]$Arguments)
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $Config.PythonPath
    $info.Arguments = (($Arguments | ForEach-Object { ConvertTo-CandidateArgument $_ }) -join ' ')
    $info.WorkingDirectory = $Config.ProjectPath
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.StandardOutputEncoding = New-Object Text.UTF8Encoding($false)
    $info.StandardErrorEncoding = New-Object Text.UTF8Encoding($false)
    # Process-local environment only; no original or machine configuration changes.
    $info.EnvironmentVariables['PYTHONUTF8'] = '1'
    $info.EnvironmentVariables['PYTHONIOENCODING'] = 'utf-8'
    $info.EnvironmentVariables['PYTHONDONTWRITEBYTECODE'] = '1'
    $info.EnvironmentVariables['TEMP'] = Join-Path $Config.LogsPath 'tmp'
    $info.EnvironmentVariables['TMP'] = Join-Path $Config.LogsPath 'tmp'
    $info.EnvironmentVariables['XDG_CACHE_HOME'] = Join-Path $Config.LogsPath 'cache'
    # Verified against installed platformdirs; yfinance uses this cache provider.
    $info.EnvironmentVariables['WIN_PD_OVERRIDE_LOCAL_APPDATA'] = Join-Path $Config.LogsPath 'cache'
    $process = New-Object Diagnostics.Process
    $process.StartInfo = $info
    try {
        if (-not $process.Start()) { throw 'Python did not start.' }
        # Drain both pipes concurrently, avoiding stdout/stderr pipe deadlocks.
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        $process.WaitForExit()
        return [pscustomobject]@{ ExitCode=$process.ExitCode
            Output=$stdout.GetAwaiter().GetResult(); Error=$stderr.GetAwaiter().GetResult() }
    }
    finally { $process.Dispose() }
}

function Test-CandidatePreflight {
    param($Config)
    $result = Invoke-CandidateProcess $Config @('-I','-B','-X','utf8',
        $Config.PreflightPath,'check',$Config.ManifestPath,$Config.BindingPath)
    if ($result.ExitCode -ne 0) { throw ("Authority/preflight failed: " + $result.Error + $result.Output) }
}

function Start-CandidatePython {
    param($Config)
    # -E/-s ignore PYTHONPATH and user site; script directory stays importable.
    return Invoke-CandidateProcess $Config @('-E','-s','-B','-X','utf8',$Config.MainPath)
}

function Write-CandidateLog {
    param($Config,[string]$Text)
    [IO.File]::AppendAllText($Config.LogPath, $Text + [Environment]::NewLine,
        (New-Object Text.UTF8Encoding($false)))
}

function Invoke-CandidateLifecycle {
    param($Config,
        [scriptblock]$Validate={param($c) Test-CandidatePreflight $c},
        [scriptblock]$RunPython={param($c) Start-CandidatePython $c},
        [scriptblock]$NewMutex={param($name) New-Object Threading.Mutex($false,$name)})
    $mutex = $null
    $owned = $false
    $completed = $false
    $code = 70
    try {
        $mutex = & $NewMutex $Config.MutexName
        try { $owned = $mutex.WaitOne(0,$false) }
        catch {
            # PowerShell may wrap the native exception (also through ScriptMethod).
            $errorObject = $_.Exception
            while ($null -ne $errorObject.InnerException) { $errorObject = $errorObject.InnerException }
            if ($errorObject -is [Threading.AbandonedMutexException]) { $owned = $true }
            else { throw }
        }
        if (-not $owned) {
            [Console]::Error.WriteLine('Another wrapper owns the global paper mutex.')
            $code = 75
        } else {
            & $Validate $Config
            # Validation must finish before creating paths or writing logs.
            [IO.Directory]::CreateDirectory((Join-Path $Config.LogsPath 'tmp')) | Out-Null
            [IO.Directory]::CreateDirectory((Join-Path $Config.LogsPath 'cache')) | Out-Null
            Write-CandidateLog $Config ("START " + (Get-Date -Format o))
            $result = & $RunPython $Config
            $code = [int]$result.ExitCode
            $completed = $true
            Write-CandidateLog $Config $result.Output
            if ($result.Error) { Write-CandidateLog $Config ("STDERR" + [Environment]::NewLine + $result.Error) }
            Write-CandidateLog $Config ("EXIT " + $code + " " + (Get-Date -Format o))
        }
    }
    catch {
        [Console]::Error.WriteLine($_.Exception.Message)
        if (-not $completed -or $code -eq 0) { $code = 70 }
    }
    finally {
        if ($null -ne $mutex) {
            try { if ($owned) { $mutex.ReleaseMutex() } }
            catch {
                [Console]::Error.WriteLine("Mutex release: " + $_.Exception.Message)
                if ($code -eq 0) { $code = 70 }
            }
            finally {
                try { $mutex.Dispose() }
                catch {
                    [Console]::Error.WriteLine("Mutex dispose: " + $_.Exception.Message)
                    if ($code -eq 0) { $code = 70 }
                }
            }
        }
    }
    # The wrapper exits only after release/disposal. Nonzero Python status survives.
    return $code
}
