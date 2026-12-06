param(
  [ValidateSet("orb", "notes", "preview")]
  [string]$Stage = "orb",
  [ValidateRange(2, 30)]
  [int]$Seconds = 8,
  [ValidateRange(1, 20)]
  [int]$WarmupSeconds = 3
)

$projectRoot = Split-Path -Parent $PSScriptRoot
$python = (Get-Command python -ErrorAction Stop).Source
$childEnv = @{
  "PYTHONPATH" = $projectRoot
  "FLOATMD_PROFILE_STAGE" = $Stage
  "FLOATMD_PROFILE_EXIT_MS" = [string]($Seconds * 1000)
}

$originalEnv = @{}
foreach ($entry in $childEnv.GetEnumerator()) {
  $originalEnv[$entry.Key] = [Environment]::GetEnvironmentVariable($entry.Key, "Process")
  [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value, "Process")
}

try {
  $process = Start-Process -FilePath $python -ArgumentList "-m", "floatmd" -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru
  Start-Sleep -Seconds ([Math]::Min($WarmupSeconds, $Seconds - 1))

  $all = Get-CimInstance Win32_Process
  $pending = @($process.Id)
  $ids = New-Object System.Collections.Generic.List[int]
  while ($pending.Count -gt 0) {
    $current = $pending[0]
    $pending = @($pending | Select-Object -Skip 1)
    if ($ids.Contains([int]$current)) { continue }
    $ids.Add([int]$current)
    foreach ($child in $all | Where-Object { $_.ParentProcessId -eq $current }) {
      $pending += [int]$child.ProcessId
    }
  }
  $live = @($ids | ForEach-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue } | Where-Object { $_ })
  $workingSet = ($live | Measure-Object WorkingSet64 -Sum).Sum
  $privateBytes = ($live | Measure-Object PrivateMemorySize64 -Sum).Sum
  [pscustomobject]@{
    stage = $Stage
    process_count = $live.Count
    working_set_mib = [Math]::Round($workingSet / 1MB, 1)
    private_bytes_mib = [Math]::Round($privateBytes / 1MB, 1)
    processes = (($live | ForEach-Object { "$($_.ProcessName):$($_.Id)" }) -join ",")
  } | Format-List
  if (-not $process.WaitForExit(($Seconds + 3) * 1000)) {
    # Only the process started by this script is a valid cleanup target.
    Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
  }
}
finally {
  foreach ($entry in $originalEnv.GetEnumerator()) {
    [Environment]::SetEnvironmentVariable($entry.Key, $entry.Value, "Process")
  }
}
