$processes = Get-MetricData 'Win32_Process'
$result['processes'] = @{
    total = ($processes | Measure-Object).Count
}
