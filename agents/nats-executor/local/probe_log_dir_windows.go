//go:build windows

package local

// sidecar 的 stderr/stdout 在 logs。Beats 的 ndjson 在 log\{小写名}，不读 logs。
var probeLogDir, probeLogBeatsRoot = probeLogDirsForOS("windows")
