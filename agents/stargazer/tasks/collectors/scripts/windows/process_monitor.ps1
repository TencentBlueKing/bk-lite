# 在目标 Windows 上按匹配规则采集进程指标，并在目标机本机做 TCP 端口探测。
# 一次调用可以带多条匹配规则，进程表和性能计数只读取一次。
# 与远程主机采集保持同一基线：PowerShell 3.0 及以上，先用 Get-WmiObject，失败再用 Get-CimInstance。
$ErrorActionPreference = "Stop"
$payloadB64 = $env:BK_PROCESS_PAYLOAD_B64
if (-not $payloadB64) {
    Write-Output '{"error":"invalid_payload"}'
    exit 0
}
try {
    $payloadJson = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($payloadB64))
    $payload = $payloadJson | ConvertFrom-Json
} catch {
    Write-Output '{"error":"invalid_payload"}'
    exit 0
}

$items = @()
if ($payload.items) {
    $items = @($payload.items)
} else {
    $items = @($payload)
}

function Get-Rows([string]$Class, [string]$Filter) {
    try {
        if ($Filter) { return @(Get-WmiObject -Class $Class -Filter $Filter -ErrorAction Stop) }
        return @(Get-WmiObject -Class $Class -ErrorAction Stop)
    } catch {
        if ($Filter) { return @(Get-CimInstance -ClassName $Class -Filter $Filter -ErrorAction Stop) }
        return @(Get-CimInstance -ClassName $Class -ErrorAction Stop)
    }
}

# 只排除本次采集会话里的 shell 和 WinRM 宿主进程；svchost、services 等系统进程不能被排除。
$sessionProcessNames = @('powershell.exe', 'pwsh.exe', 'cmd.exe', 'wsmprovhost.exe', 'conhost.exe')

function Get-ExcludedProcessIds {
    $excluded = @{}
    $current = [int]$PID
    $excluded[$current] = $true
    $guard = 0
    while ($guard -lt 16) {
        $guard += 1
        $row = @(Get-Rows 'Win32_Process' "ProcessId=$current") | Select-Object -First 1
        if (-not $row) { break }
        $parent = [int]$row.ParentProcessId
        if ($parent -le 0 -or $parent -eq $current -or $excluded.ContainsKey($parent)) { break }
        $parentRow = @(Get-Rows 'Win32_Process' "ProcessId=$parent") | Select-Object -First 1
        if (-not $parentRow) { break }
        if ($sessionProcessNames -notcontains ([string]$parentRow.Name).ToLowerInvariant()) { break }
        $excluded[$parent] = $true
        $current = $parent
    }
    return $excluded
}

function New-ProcessRegex([string]$Pattern) {
    # ECMAScript 让 \d \w \b 按 ASCII 口径匹配，与本机 Telegraf 使用的 Go 正则一致。
    return New-Object System.Text.RegularExpressions.Regex(
        $Pattern,
        [System.Text.RegularExpressions.RegexOptions]::ECMAScript
    )
}

function Test-PatternValid([string]$Pattern) {
    try {
        [void](New-ProcessRegex $Pattern)
        return $true
    } catch {
        return $false
    }
}

function Test-ProcessMatch([string]$Name, [string]$CommandLine, [string]$Pattern) {
    # 与本机 Telegraf procstat 的 pattern 一致：只匹配命令行，空命令行也参与匹配。
    if ($null -eq $CommandLine) { $CommandLine = "" }
    if ((New-ProcessRegex $Pattern).IsMatch($CommandLine)) { return $true }
    return $false
}

function Get-PortResults($Ports, [string]$ProbeAddress) {
    $portItems = @()
    foreach ($port in @($Ports)) {
        $portText = [string]$port
        if (-not $portText) { continue }
        $resultCode = 2
        $client = $null
        try {
            $client = New-Object System.Net.Sockets.TcpClient
            $async = $client.BeginConnect($ProbeAddress, [int]$portText, $null, $null)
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
    return $portItems
}

try {
    $excluded = Get-ExcludedProcessIds
    $processes = @(Get-Rows 'Win32_Process' '' | Where-Object {
        -not $excluded.ContainsKey([int]$_.ProcessId) -and ([string]$_.CommandLine) -notlike '*BK_PROCESS_PAYLOAD_B64*'
    })
} catch {
    Write-Output '{"error":"process_query_failed"}'
    exit 0
}

$matchedByItem = @{}
$needPerf = $false
for ($index = 0; $index -lt $items.Count; $index++) {
    $pattern = [string]$items[$index].pattern
    $matchedByItem[$index] = @()
    if (-not $pattern -or -not (Test-PatternValid $pattern)) { continue }
    foreach ($proc in $processes) {
        if (Test-ProcessMatch -Name ([string]$proc.Name) -CommandLine ([string]$proc.CommandLine) -Pattern $pattern) {
            $matchedByItem[$index] += $proc
            $needPerf = $true
        }
    }
}

$totalMem = 0.0
$perfByPid = @{}
if ($needPerf) {
    try {
        $os = @(Get-Rows 'Win32_OperatingSystem' '') | Select-Object -First 1
        $totalMem = [double]($os.TotalVisibleMemorySize) * 1024
    } catch {
        $totalMem = 0.0
    }
    try {
        foreach ($row in @(Get-Rows 'Win32_PerfFormattedData_PerfProc_Process' '')) {
            $perfByPid[[int]$row.IDProcess] = $row
        }
    } catch {
        $perfByPid = @{}
    }
}

$results = @()
for ($index = 0; $index -lt $items.Count; $index++) {
    $item = $items[$index]
    $pattern = [string]$item.pattern
    $probeAddress = [string]$item.probe_address
    if (-not $probeAddress) { $probeAddress = "127.0.0.1" }
    if (-not $pattern) {
        $results += @{ lookup_ok = $false; error = "missing_pattern" }
        continue
    }
    if (-not (Test-PatternValid $pattern)) {
        $results += @{ lookup_ok = $false; error = "invalid_pattern" }
        continue
    }

    $matched = @($matchedByItem[$index])
    $cpuUsage = 0.0
    $cpuKnown = $false
    $memoryRss = [int64]0
    $memoryUsage = 0.0
    $numThreads = 0
    $numFds = 0
    foreach ($proc in $matched) {
        $perfRow = $perfByPid[[int]$proc.ProcessId]
        if ($perfRow) {
            $cpuKnown = $true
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
    if ($matched.Count -gt 0 -and $totalMem -gt 0) {
        $memoryUsage = [math]::Round(($memoryRss / $totalMem) * 100, 4)
    }

    $result = @{
        lookup_ok = $true
        matched_count = $matched.Count
        memory_usage = $memoryUsage
        memory_rss = $memoryRss
        num_threads = $numThreads
        num_fds = $numFds
        ports = @(Get-PortResults -Ports $item.ports -ProbeAddress $probeAddress)
    }
    if ($cpuKnown) {
        $result.cpu_usage = [math]::Round($cpuUsage, 4)
    }
    $results += $result
}

@{ results = $results } | ConvertTo-Json -Compress -Depth 6
