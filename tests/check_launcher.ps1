param([string]$Repository,[string]$Sandbox,[string]$PythonPath)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
if (Test-Path -LiteralPath $Sandbox) { throw 'Fresh test sandbox required' }
[IO.Directory]::CreateDirectory($Sandbox) | Out-Null
. (Join-Path $Repository 'deployment\launcher-core.ps1')
$script:Tests=0
function Assert-Check { param([bool]$Condition,[string]$Message)
    if (-not $Condition) { throw $Message }
}
function Config-For { param([string]$Name)
    $root=Join-Path $Sandbox $Name
    [IO.Directory]::CreateDirectory($root) | Out-Null
    return [pscustomobject]@{ ProjectPath=$root;PythonPath=$PythonPath
        MainPath=(Join-Path $root 'synthetic.py')
        LogsPath=(Join-Path $root 'logs');LogPath=(Join-Path $root 'logs\runtime.log')
        MutexName=('Local\CandidateTest-'+[guid]::NewGuid()) }
}
function Fake-Mutex { param([bool]$Owned=$true,[bool]$Abandoned=$false)
    $m=[pscustomobject]@{Owned=$Owned;Abandoned=$Abandoned;Released=$false;Disposed=$false}
    $m | Add-Member ScriptMethod WaitOne {
        param($timeout,$context)
        if ($this.Abandoned) { throw (New-Object Threading.AbandonedMutexException) }
        return $this.Owned
    }
    $m | Add-Member ScriptMethod ReleaseMutex {$this.Released=$true}
    $m | Add-Member ScriptMethod Dispose {$this.Disposed=$true}
    return $m
}
function Case { param([string]$Name,[scriptblock]$Body)
    & $Body
    $script:Tests++
    Write-Output ("PASS "+$Name)
}

Case 'parse wrapper and components without executing them' {
    foreach ($relative in @('run_bot.ps1','deployment\launcher-core.ps1')) {
        $tokens=$null;$errors=$null
        $ast=[Management.Automation.Language.Parser]::ParseFile((Join-Path $Repository $relative),[ref]$tokens,[ref]$errors)
        Assert-Check ($errors.Count -eq 0) ("Parse error "+$relative)
        if ($relative -eq 'run_bot.ps1') {
            $text=$ast.Extent.Text
            Assert-Check ($text -match 'Get-CandidateConfiguration -Root \$PSScriptRoot') 'Wrapper root not anchored'
            Assert-Check ($text -match 'exit \$ExitCode') 'Wrapper does not propagate exit'
            Assert-Check ($text -notmatch 'trading-bot"|Start-Process|main.py') 'Unexpected wrapper bypass'
        }
    }
}

Case 'configuration rejects relocated release' {
    $c=Config-For 'relocated'
    $manifest=@{format=1;planned_root='C:\wrong-root';interpreter=@{executable=$PythonPath}}
    [IO.File]::WriteAllText((Join-Path $c.ProjectPath 'runtime-manifest.json'),($manifest|ConvertTo-Json -Depth 4))
    $failed=$false
    try { Get-CandidateConfiguration $c.ProjectPath | Out-Null } catch {$failed=$true}
    Assert-Check $failed 'Moved release accepted'
}

Case 'preflight failure disposes mutex without log writes or child' {
    $c=Config-For 'invalid'
    $m=Fake-Mutex
    $script:Invoked=$false
    $code=Invoke-CandidateLifecycle $c -NewMutex {$m} -Validate {throw 'injected wrong authority'} -RunPython {$script:Invoked=$true}
    Assert-Check ($code -eq 70 -and $m.Released -and $m.Disposed -and -not $script:Invoked) 'Invalid authority did not fail closed'
    Assert-Check (-not (Test-Path -LiteralPath $c.LogsPath)) 'Invalid authority wrote logs'
}

Case 'contention never starts Python and disposes without release' {
    $c=Config-For 'busy'
    $m=Fake-Mutex $false
    $code=Invoke-CandidateLifecycle $c -NewMutex {$m} -Validate {throw 'should not validate'}
    Assert-Check ($code -eq 75 -and -not $m.Released -and $m.Disposed) 'Contention handling wrong'
}

Case 'nonzero Python result retained after release and logged locally' {
    $c=Config-For 'failed-python'
    $m=Fake-Mutex
    $code=Invoke-CandidateLifecycle $c -NewMutex {$m} -Validate {} -RunPython {[pscustomobject]@{ExitCode=23;Output='synthetic stdout';Error='synthetic stderr'}}
    Assert-Check ($code -eq 23 -and $m.Released -and $m.Disposed) 'Python status lost'
    $text=[IO.File]::ReadAllText($c.LogPath)
    Assert-Check ($text -match 'EXIT 23' -and $text -match 'synthetic stderr') 'Missing local log'
}

Case 'abandoned mutex is owned and released' {
    $c=Config-For 'abandoned'
    $m=Fake-Mutex $true $true
    $code=Invoke-CandidateLifecycle $c -NewMutex {$m} -Validate {} -RunPython {[pscustomobject]@{ExitCode=0;Output='';Error=''}}
    Assert-Check ($code -eq 0 -and $m.Released -and $m.Disposed) 'Abandoned mutex not recovered'
}

Case 'child start failure releases resources' {
    $c=Config-For 'spawn-failure'
    $m=Fake-Mutex
    $code=Invoke-CandidateLifecycle $c -NewMutex {$m} -Validate {} -RunPython {throw 'spawn injected'}
    Assert-Check ($code -eq 70 -and $m.Released -and $m.Disposed) 'Start failure leaked resources'
}

Case 'Windows quoting, workdir, utf8 and no pipe deadlock' {
    $c=Config-For 'space and unicode'
    $probe="import os,sys,json; print(json.dumps({'args':sys.argv[1:],'cwd':os.getcwd(),'tmp':os.environ['TMP'],'cache':os.environ['WIN_PD_OVERRIDE_LOCAL_APPDATA']})); sys.stderr.write('E'*150000); sys.stdout.write('O'*150000); sys.exit(31)"
    $arguments=@('spaced value','trailing\','a"quoted"b','')
    $result=Invoke-CandidateProcess $c (@('-I','-B','-X','utf8','-c',$probe)+$arguments)
    Assert-Check ($result.ExitCode -eq 31 -and $result.Error.Length -eq 150000) 'Pipe or status failure'
    $first=($result.Output -split "\r?\n")[0] | ConvertFrom-Json
    Assert-Check ($first.cwd -eq $c.ProjectPath -and $first.tmp -eq (Join-Path $c.LogsPath 'tmp')) 'Unexpected child paths'
    for ($i=0;$i -lt $arguments.Count;$i++) { Assert-Check ($first.args[$i] -ceq $arguments[$i]) 'Quoted argument changed' }
    Assert-Check ($first.cache -eq (Join-Path $c.LogsPath 'cache')) 'Wrong cache root'
}

Case 'real child exit reaches scheduler-style caller after real mutex release' {
    $c=Config-For 'scheduler-probe'
    [IO.File]::WriteAllText($c.MainPath,"import sys; print('synthetic child'); sys.exit(27)")
    $harness=Join-Path $c.ProjectPath 'exit-probe.ps1'
    $core=Join-Path $Repository 'deployment\launcher-core.ps1'
    $body=". '"+$core.Replace("'","''")+"'"+[Environment]::NewLine
    $body+='$c = '+ "([pscustomobject]@{ProjectPath='"+$c.ProjectPath+"';PythonPath='"+$PythonPath+"';MainPath='"+$c.MainPath+"';LogsPath='"+$c.LogsPath+"';LogPath='"+$c.LogPath+"';MutexName='"+$c.MutexName+"'})"+[Environment]::NewLine
    $body+='$code=Invoke-CandidateLifecycle $c -Validate {}; exit $code'
    [IO.File]::WriteAllText($harness,$body)
    $shellConfig=[pscustomobject]@{PythonPath=(Join-Path $PSHOME 'powershell.exe');ProjectPath=$c.ProjectPath;LogsPath=$c.LogsPath}
    $result=Invoke-CandidateProcess $shellConfig @('-NoProfile','-ExecutionPolicy','Bypass','-File',$harness)
    Assert-Check ($result.ExitCode -eq 27) 'Caller did not receive Python code'
    $mutex=New-Object Threading.Mutex($false,$c.MutexName)
    try {
        $owned=$mutex.WaitOne(0,$false)
        Assert-Check $owned 'Actual mutex still owned'
        if ($owned) {$mutex.ReleaseMutex()}
    } finally {$mutex.Dispose()}
}

Case 'installed cache provider respects child-only cache override' {
    $c=Config-For 'cache-provider'
    $probe="import platformdirs,os; assert os.path.commonpath([platformdirs.user_cache_dir(),os.environ['WIN_PD_OVERRIDE_LOCAL_APPDATA']]) == os.environ['WIN_PD_OVERRIDE_LOCAL_APPDATA']; print('cache local')"
    $result=Invoke-CandidateProcess $c @('-I','-B','-X','utf8','-c',$probe)
    Assert-Check ($result.ExitCode -eq 0) ('Cache escaped candidate '+$result.Error)
}

@{tests=$script:Tests;failures=0;bot_executed=$false;global_production_mutex_used=$false} | ConvertTo-Json |
    Set-Content -LiteralPath (Join-Path $Sandbox 'resultado.json') -Encoding UTF8
Write-Output ("RESULT tests="+$script:Tests+" failures=0")
