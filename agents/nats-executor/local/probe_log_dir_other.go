//go:build !linux && !windows

package local

// 开发机不是节点操作系统。空目录让误调用失败，而不会去读 /opt。
const probeLogDir = ""
