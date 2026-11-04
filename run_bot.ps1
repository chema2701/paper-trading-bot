# Candidate entry point. Main is invoked only after manifest/authority checks.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ExitCode = 70
try {
    . (Join-Path $PSScriptRoot 'deployment\launcher-core.ps1')
    $Config = Get-CandidateConfiguration -Root $PSScriptRoot
    $ExitCode = Invoke-CandidateLifecycle -Config $Config
}
catch {
    [Console]::Error.WriteLine("Candidate launcher: " + $_.Exception.Message)
}
exit $ExitCode
