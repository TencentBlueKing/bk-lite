package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestBulkModeRejectsURLFlags(t *testing.T) {
	if err := validateBulkModeSelection("https://node.example/session", "", "batch-token"); err == nil {
		t.Fatal("expected --url and --bulk-token together to fail")
	}
	if err := validateBulkModeSelection("", "session.url", "batch-token"); err == nil {
		t.Fatal("expected --url-file and --bulk-token together to fail")
	}
	if err := validateBulkModeSelection("", "", "batch-token"); err != nil {
		t.Fatalf("bulk mode alone should be accepted: %v", err)
	}
	if err := validateBulkModeSelection("https://node.example/session", "", ""); err != nil {
		t.Fatalf("remote mode should keep its own flag check: %v", err)
	}
}

func TestBulkHostChecksDoNotEnroll(t *testing.T) {
	client := &http.Client{Transport: roundTripFunc(func(request *http.Request) (*http.Response, error) {
		t.Fatalf("enroll request was sent: %s", request.URL)
		return nil, nil
	})}
	cases := []struct {
		name  string
		facts bulkHostFacts
		want  string
	}{
		{
			name:  "ip",
			facts: bulkHostFacts{NodeIP: "not-an-ip", Hostname: "win-01", GoArch: "amd64", LocalIPv4s: []string{"10.0.0.8"}},
			want:  "IP 地址不合法",
		},
		{
			name:  "ipv6",
			facts: bulkHostFacts{NodeIP: "2001:db8::1", Hostname: "win-01", GoArch: "amd64", LocalIPv4s: []string{"10.0.0.8"}},
			want:  "IP 地址不合法",
		},
		{
			name:  "nic",
			facts: bulkHostFacts{NodeIP: "10.0.0.8", Hostname: "win-01", GoArch: "amd64", LocalIPv4s: []string{"10.0.0.1"}},
			want:  "本机网卡上没有这个地址",
		},
		{
			name:  "hostname",
			facts: bulkHostFacts{NodeIP: "10.0.0.8", Hostname: " \n", GoArch: "amd64", LocalIPv4s: []string{"10.0.0.8"}},
			want:  "读不到主机名",
		},
		{
			name:  "arch",
			facts: bulkHostFacts{NodeIP: "10.0.0.8", Hostname: "win-01", GoArch: "arm64", LocalIPv4s: []string{"10.0.0.8"}},
			want:  "没有匹配的控制器版本",
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			_, _, err := enrollBulk(client, "https://node.example", "batch-token", tc.facts, true)
			if err == nil || err.Error() != tc.want {
				t.Fatalf("error = %v, want %s", err, tc.want)
			}
		})
	}
}

func TestBulkEnrollSubmitsWindowsFields(t *testing.T) {
	var form url.Values
	server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		if request.URL.Path != "/api/v1/node_mgmt/open_api/installer/bulk_enroll" {
			t.Errorf("path = %s", request.URL.Path)
		}
		if err := request.ParseForm(); err != nil {
			t.Errorf("parse form: %v", err)
		}
		form = request.PostForm
		_, _ = io.WriteString(writer, "install-token\r\nnode-id\r\n")
	}))
	defer server.Close()

	facts := bulkHostFacts{NodeIP: "10.0.0.8", Hostname: "win-01", GoArch: "amd64", LocalIPv4s: []string{"10.0.0.8"}}
	installToken, nodeID, err := enrollBulk(server.Client(), server.URL, "batch-token", facts, false)
	if err != nil {
		t.Fatalf("enroll: %v", err)
	}
	if installToken != "install-token" || nodeID != "node-id" {
		t.Fatalf("tokens = %q %q", installToken, nodeID)
	}
	if form.Get("os") != "windows" || form.Get("cpu_architecture") != "x86_64" {
		t.Fatalf("form = %v", form)
	}
	if form.Get("token") != "batch-token" || form.Get("node_ip") != "10.0.0.8" || form.Get("hostname") != "win-01" {
		t.Fatalf("form = %v", form)
	}
}

func TestBulkEnrollRejectsHTTPBeforeSending(t *testing.T) {
	client := &http.Client{Transport: roundTripFunc(func(request *http.Request) (*http.Response, error) {
		t.Fatal("http request was sent")
		return nil, nil
	})}
	facts := bulkHostFacts{NodeIP: "10.0.0.8", Hostname: "win-01", GoArch: "amd64", LocalIPv4s: []string{"10.0.0.8"}}
	_, _, err := enrollBulk(client, "http://node.example", "batch-token", facts, true)
	if err == nil {
		t.Fatal("expected HTTP server to be rejected")
	}
}

func TestBulkSessionURLStripsSlash(t *testing.T) {
	got, err := bulkSessionURL("https://node.example/", "install token", true)
	if err != nil {
		t.Fatal(err)
	}
	want := "https://node.example/api/v1/node_mgmt/open_api/installer/session?token=install+token"
	if got != want {
		t.Fatalf("session URL = %s", got)
	}
}

func TestBulkFailureStageMapping(t *testing.T) {
	if bulkFailureStage("fetch_session") != "download" || bulkFailureStage("download_package") != "download" {
		t.Fatal("download stages were not mapped")
	}
	if bulkFailureStage("prepare_directories") != "install" || bulkFailureStage("") != "install" {
		t.Fatal("other failures were not mapped to install")
	}
	if bulkFailureStage("interrupted") != "interrupted" {
		t.Fatal("interrupt stage was not preserved")
	}
}

func TestBulkResultRetriesAndKeepsExitCode(t *testing.T) {
	previous := bulkResultRetryDelay
	bulkResultRetryDelay = 0
	t.Cleanup(func() { bulkResultRetryDelay = previous })

	var calls int
	server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		calls++
		if err := request.ParseForm(); err != nil {
			t.Errorf("parse form: %v", err)
		}
		if request.PostForm.Get("stage") != "download" || request.PostForm.Get("exit_code") != "7" {
			t.Errorf("form = %v", request.PostForm)
		}
		if calls < 4 {
			writer.WriteHeader(http.StatusBadGateway)
			return
		}
		writer.WriteHeader(http.StatusOK)
	}))
	defer server.Close()

	exitCode := 7
	postBulkResult(server.Client(), server.URL, "batch-token", "node-id", "failed", "download", "", "", exitCode)
	if calls != 4 {
		t.Fatalf("attempts = %d", calls)
	}
	if exitCode != 7 {
		t.Fatalf("exit code changed to %d", exitCode)
	}
}

func TestBulkSuccessReportOmitsStage(t *testing.T) {
	var form url.Values
	server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		if err := request.ParseForm(); err != nil {
			t.Errorf("parse form: %v", err)
		}
		form = request.PostForm
		writer.WriteHeader(http.StatusOK)
	}))
	defer server.Close()

	postBulkResult(server.Client(), server.URL, "batch-token", "node-id", "success", "", "clock_check", "disk", 0)
	if _, sent := form["stage"]; sent {
		t.Fatalf("success report included stage: %v", form)
	}
	if _, sent := form["exit_code"]; sent {
		t.Fatalf("success report included exit code: %v", form)
	}
	if _, sent := form["step"]; sent {
		t.Fatalf("success report included step: %v", form)
	}
	if _, sent := form["error_type"]; sent {
		t.Fatalf("success report included error type: %v", form)
	}
	if form.Get("outcome") != "success" {
		t.Fatalf("form = %v", form)
	}
}

func TestBulkResultClientTimeouts(t *testing.T) {
	if bulkResultRetryDelay != 2*time.Second {
		t.Fatalf("retry delay = %s", bulkResultRetryDelay)
	}
	if bulkResultAttempts != 4 {
		t.Fatalf("attempts = %d", bulkResultAttempts)
	}
	client := newBulkResultHTTPClient(true, true)
	if client.Timeout != 15*time.Second {
		t.Fatalf("total timeout = %s", client.Timeout)
	}
	if bulkResultDialer().Timeout != 5*time.Second {
		t.Fatalf("connect timeout = %s", bulkResultDialer().Timeout)
	}
	if client.CheckRedirect == nil {
		t.Fatal("require-https client lost redirect checks")
	}
}

func TestBulkStderrRedactsSecrets(t *testing.T) {
	secrets := &bulkSecretList{}
	captureSessionSecrets([]byte(`{"storage":{"nats_password":"nats-password-sentinel","file_key":"packages/controller.zip"},"package":{"file_key":"packages/controller.zip"}}`), secrets)
	secrets.add("batch-token", "install-token", "https://node.example/session?token=install-token")
	message := secrets.redact("ERROR batch-token install-token https://node.example/session?token=install-token nats-password-sentinel packages/controller.zip")
	for _, secret := range []string{"batch-token", "install-token", "nats-password-sentinel", "packages/controller.zip", "https://node.example/session?token=install-token"} {
		if strings.Contains(message, secret) {
			t.Fatalf("secret %s remained in %q", secret, message)
		}
	}
}

func TestRedactBulkEventRemovesSessionAndPackageAddress(t *testing.T) {
	secrets := &bulkSecretList{}
	secrets.add("install-token", "https://node.example/session?token=install-token", "packages/controller.zip")
	previous := bulkStderrRedactor
	bulkStderrRedactor = secrets.redact
	t.Cleanup(func() { bulkStderrRedactor = previous })

	event := InstallerEvent{
		Message: "Fetch failed: https://node.example/session?token=install-token",
		Error:   "install-token",
		FileKey: "packages/controller.zip",
		Bucket:  "installer",
	}
	redactBulkEvent(&event)
	combined := event.Message + event.Error + event.FileKey + event.Bucket
	for _, secret := range []string{"install-token", "https://node.example/session?token=install-token", "packages/controller.zip"} {
		if strings.Contains(combined, secret) {
			t.Fatalf("secret %s remained in %+v", secret, event)
		}
	}
	if event.Bucket != "installer" {
		t.Fatalf("bucket changed: %q", event.Bucket)
	}
}

func TestEmitBulkResultReportsOnce(t *testing.T) {
	var calls int
	setBulkResultReporter(func(outcome, stage, step, errorType string, exitCode int) {
		calls++
		if outcome != "failed" || stage != "download" || step != "fetch_session" || errorType != "connection" || exitCode != 1 {
			t.Fatalf("report = %s %s %s %s %d", outcome, stage, step, errorType, exitCode)
		}
	})
	t.Cleanup(func() { setBulkResultReporter(nil) })
	emitBulkFailure("fetch_session", 1, "connection")
	emitBulkFailure("install", 9, "disk")
	if calls != 1 {
		t.Fatalf("reports = %d", calls)
	}
}

func TestBulkFailureReportIncludesAllowlistedDetail(t *testing.T) {
	var form url.Values
	server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		if err := request.ParseForm(); err != nil {
			t.Errorf("parse form: %v", err)
		}
		form = request.PostForm
		writer.WriteHeader(http.StatusOK)
	}))
	defer server.Close()

	postBulkResult(server.Client(), server.URL, "batch-token", "node-id", "failed", "install", "clock_check", "clock_skew", 1)
	if form.Get("step") != "clock_check" || form.Get("error_type") != "clock_skew" || form.Get("exit_code") != "1" || form.Get("stage") != "install" {
		t.Fatalf("form = %v", form)
	}
}

func TestEmitBulkFailureDropsUnknownDetail(t *testing.T) {
	setBulkResultReporter(func(_, stage, step, errorType string, exitCode int) {
		if stage != "install" || step != "" || errorType != "" || exitCode != 1 {
			t.Fatalf("report = %s %s %s %d", stage, step, errorType, exitCode)
		}
	})
	t.Cleanup(func() { setBulkResultReporter(nil) })
	emitBulkFailure("客户端原文", 1, "自由文本")
}

func TestWriteBulkDiagWritesOnlyAllowlistedFields(t *testing.T) {
	path := filepath.Join(t.TempDir(), "diag")
	t.Setenv("BKLITE_BULK_DIAG", path)
	writeBulkDiag("extract_package", "disk")
	body, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if string(body) != "step=extract_package\nerror_type=disk\n" {
		t.Fatalf("diag = %q", body)
	}

	rejected := filepath.Join(t.TempDir(), "rejected")
	t.Setenv("BKLITE_BULK_DIAG", rejected)
	writeBulkDiag("自由文本", "injected")
	if _, err := os.Stat(rejected); !os.IsNotExist(err) {
		t.Fatalf("unknown detail was written: %v", err)
	}
}
