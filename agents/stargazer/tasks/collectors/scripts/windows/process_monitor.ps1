# 在目标 Windows 上按匹配规则采集进程指标，并在目标机本机做 TCP 端口探测。
$ErrorActionPreference = "Stop"
$payloadB64 = $env:BK_PROCESS_PAYLOAD_B64
if (-not $payloadB64) {
    Write-Output '{"lookup_ok":false,"error":"missing_payload"}'
    exit 0
}
try {
    $payloadJson = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($payloadB64))
    $payload = $payloadJson | ConvertFrom-Json
} catch {
    Write-Output '{"lookup_ok":false,"error":"invalid_payload"}'
    exit 0
}

$pattern = [string]$payload.pattern
$probeAddress = [string]$payload.probe_address
if (-not $probeAddress) { $probeAddress = "127.0.0.1" }
if (-not $pattern) {
    Write-Output '{"lookup_ok":false,"error":"missing_pattern"}'
    exit 0
}
try {
    [void][regex]::new($pattern)
} catch {
    Write-Output '{"lookup_ok":false,"error":"invalid_pattern"}'
    exit 0
}

function Test-ProcessMatch([string]$Name, [string]$CommandLine, [string]$Pattern) {
    if ($Name -and ($Name -match $Pattern)) { return $true }
    if ($CommandLine -and ($CommandLine -match $Pattern)) { return $true }
    return $false
}

$processes = @(Get-CimInstance -ClassName Win32_Process)
$matched = @()
foreach ($proc in $processes) {
    if (Test-ProcessMatch -Name ([string]$proc.Name) -CommandLine ([string]$proc.CommandLine) -Pattern $pattern) {
        $matched += $proc
    }
}

$cpuUsage = 0.0
$memoryRss = [int64]0
$memoryUsage = 0.0
$numThreads = 0
$numFds = 0
if ($matched.Count -gt 0) {
    $os = Get-CimInstance -ClassName Win32_OperatingSystem
    $totalMem = [double]($os.TotalVisibleMemorySize) * 1024
    $perf = @(Get-CimInstance -ClassName Win32_PerfFormattedData_PerfProc_Process)
    $perfByPid = @{}
    foreach ($row in $perf) {
        $perfByPid[[int]$row.IDProcess] = $row
    }
    foreach ($proc in $matched) {
        $processId = [int]$proc.ProcessId
        $perfRow = $perfByPid[$processId]
        if ($perfRow) {
            $cpuUsage += [double]$perfRow.PercentProcessorTime
            $memoryRss += [int64]$perfRow.WorkingSet
            $numThreads += [int]$perfRow.ThreadCount
            $numFds += [int]$perfRow.HandleCount
        } else {
            $memoryRss += [int64]$proc.WorkingSetSize
            $numThreads += [int]$proc.ThreadCount
            $numFds += [int]$proc.HandleCount
        }
    }
    if ($totalMem -gt 0) {
        $memoryUsage = [math]::Round(($memoryRss / $totalMem) * 100, 4)
    }
}

$portItems = @()
foreach ($port in @($payload.ports)) {
    $portText = [string]$port
    if (-not $portText) { continue }
    $resultCode = 2
    $client = $null
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $async = $client.BeginConnect($probeAddress, [int]$portText, $null, $null)
        if ($async.AsyncWaitHandle.WaitOne(3000, $false) -and $client.Connected) {
            $client.EndConnect($async)
            $resultCode = 0
        }
    } catch {
        $resultCode = 2
    } finally {
        if ($client) { $client.Close() }
    }
    $portItems += @{ port = $portText; result_code = $resultCode }
}

$result = @{
    lookup_ok = $true
    matched_count = $matched.Count
    cpu_usage = [math]::Round($cpuUsage, 4)
    memory_usage = $memoryUsage
    memory_rss = $memoryRss
    num_threads = $numThreads
    num_fds = $numFds
    ports = $portItems
}
$result | ConvertTo-Json -Compress -Depth 4
