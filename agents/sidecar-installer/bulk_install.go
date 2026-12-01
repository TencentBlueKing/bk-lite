package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

const (
	bulkResultAttempts       = 4
	bulkResultConnectTimeout = 5 * time.Second
	bulkResultTotalTimeout   = 15 * time.Second
)

var bulkResultRetryDelay = 2 * time.Second

var (
	bulkReportMu       sync.Mutex
	bulkResultReporter func(outcome, stage string, exitCode int)
	bulkStderrRedactor func(string) string
)

type bulkHostFacts struct {
	NodeIP     string
	Hostname   string
	GoArch     string
	LocalIPv4s []string
}

func validateBulkModeSelection(configURL, configURLFile, bulkToken string) error {
	if strings.TrimSpace(bulkToken) == "" {
		return nil
	}
	if strings.TrimSpace(configURL) != "" || strings.TrimSpace(configURLFile) != "" {
		return errors.New("--url, --url-file and --bulk-token cannot be used together")
	}
	return nil
}

func assessBulkHost(facts bulkHostFacts) error {
	nodeIP := strings.TrimSpace(facts.NodeIP)
	if !isIPv4(nodeIP) {
		return errors.New("IP 地址不合法")
	}
	if !containsExact(facts.LocalIPv4s, nodeIP) {
		return errors.New("本机网卡上没有这个地址")
	}
	if strings.TrimSpace(facts.Hostname) == "" {
		return errors.New("读不到主机名")
	}
	if facts.GoArch != "amd64" {
		return errors.New("没有匹配的控制器版本")
	}
	return nil
}

func isIPv4(value string) bool {
	trimmed := strings.TrimSpace(value)
	if trimmed == "" || strings.Contains(trimmed, ":") {
		return false
	}
	parsed := net.ParseIP(trimmed)
	return parsed != nil && parsed.To4() != nil
}

func containsExact(values []string, want string) bool {
	for _, value := range values {
		if value == want {
			return true
		}
	}
	return false
}

func bulkEnrollForm(batchToken string, facts bulkHostFacts) url.Values {
	form := url.Values{}
	form.Set("token", batchToken)
	form.Set("node_ip", strings.TrimSpace(facts.NodeIP))
	form.Set("hostname", strings.TrimSpace(facts.Hostname))
	form.Set("cpu_architecture", "x86_64")
	form.Set("os", "windows")
	return form
}

func bulkEndpoint(server, path string, requireHTTPS bool) (string, error) {
	base := strings.TrimRight(strings.TrimSpace(server), "/")
	if requireHTTPS {
		if err := validateHTTPSURL(base); err != nil {
			return "", err
		}
	} else if base == "" {
		return "", errors.New("HTTPS URL is required")
	}
	return base + path, nil
}

func bulkSessionURL(server, installToken string, requireHTTPS bool) (string, error) {
	base, err := bulkEndpoint(server, "", requireHTTPS)
	if err != nil {
		return "", err
	}
	return base + "/api/v1/node_mgmt/open_api/installer/session?token=" + url.QueryEscape(installToken), nil
}

func enrollBulk(client *http.Client, server, batchToken string, facts bulkHostFacts, requireHTTPS bool) (string, string, error) {
	if err := assessBulkHost(facts); err != nil {
		return "", "", err
	}
	endpoint, err := bulkEndpoint(server, "/api/v1/node_mgmt/open_api/installer/bulk_enroll", requireHTTPS)
	if err != nil {
		return "", "", errors.New("安装受理失败")
	}
	status, body, err := postBulkEnroll(client, endpoint, bulkEnrollForm(batchToken, facts))
	if err != nil {
		return "", "", errors.New("安装受理失败")
	}
	if status != http.StatusOK {
		message := strings.TrimSpace(body)
		if message == "" {
			return "", "", errors.New("安装受理失败")
		}
		return "", "", errors.New(message)
	}
	return parseBulkEnrollBody(body)
}

func parseBulkEnrollBody(body string) (string, string, error) {
	lines := strings.Split(strings.ReplaceAll(body, "\r\n", "\n"), "\n")
	if len(lines) < 2 || strings.TrimSpace(lines[0]) == "" || strings.TrimSpace(lines[1]) == "" {
		return "", "", errors.New("安装受理失败")
	}
	return strings.TrimSpace(lines[0]), strings.TrimSpace(lines[1]), nil
}

func postBulkEnroll(client *http.Client, endpoint string, form url.Values) (int, string, error) {
	response, err := client.PostForm(endpoint, form)
	if err != nil {
		return 0, "", err
	}
	defer response.Body.Close()
	body, err := io.ReadAll(io.LimitReader(response.Body, 4096))
	if err != nil {
		return response.StatusCode, "", err
	}
	return response.StatusCode, string(body), nil
}

func bulkFailureStage(step string) string {
	switch step {
	case "fetch_session", "download_package":
		return "download"
	case "interrupted":
		return "interrupted"
	default:
		return "install"
	}
}

func postBulkResult(client *http.Client, endpoint, batchToken, nodeID, outcome, stage string, exitCode int) {
	form := url.Values{}
	form.Set("token", batchToken)
	form.Set("node_id", nodeID)
	form.Set("outcome", outcome)
	if stage != "" {
		form.Set("stage", stage)
	}
	if outcome != "success" {
		form.Set("exit_code", strconv.Itoa(exitCode))
	}
	for attempt := 1; attempt <= bulkResultAttempts; attempt++ {
		if err := postBulkForm(client, endpoint, form); err == nil {
			return
		}
		if attempt < bulkResultAttempts {
			time.Sleep(bulkResultRetryDelay)
		}
	}
}

func postBulkForm(client *http.Client, endpoint string, form url.Values) error {
	response, err := client.PostForm(endpoint, form)
	if err != nil {
		return err
	}
	defer response.Body.Close()
	_, _ = io.Copy(io.Discard, response.Body)
	if response.StatusCode != http.StatusOK {
		return errors.New("bulk result was not accepted")
	}
	return nil
}

func setBulkResultReporter(reporter func(outcome, stage string, exitCode int)) {
	bulkReportMu.Lock()
	bulkResultReporter = reporter
	bulkReportMu.Unlock()
}

func emitBulkResult(outcome, stage string, exitCode int) bool {
	bulkReportMu.Lock()
	reporter := bulkResultReporter
	bulkResultReporter = nil
	bulkReportMu.Unlock()
	if reporter == nil {
		return false
	}
	reporter(outcome, stage, exitCode)
	return true
}

func emitBulkFailure(step string, exitCode int) {
	emitBulkResult("failed", bulkFailureStage(step), exitCode)
}

func watchBulkInterrupt() {
	signals := make(chan os.Signal, 1)
	signal.Notify(signals, os.Interrupt, syscall.SIGTERM)
	go func() {
		<-signals
		if emitBulkResult("failed", "interrupted", 130) {
			os.Exit(130)
		}
	}()
}

func newInstallHTTPClient(skipTLS, requireHTTPS bool) *http.Client {
	client := newHTTPClient(skipTLS)
	if requireHTTPS {
		client.CheckRedirect = func(request *http.Request, _ []*http.Request) error {
			return validateHTTPSURL(request.URL.String())
		}
	}
	return client
}

func bulkResultDialer() *net.Dialer {
	return &net.Dialer{Timeout: bulkResultConnectTimeout}
}

func newBulkResultHTTPClient(skipTLS, requireHTTPS bool) *http.Client {
	base := newHTTPClient(skipTLS)
	transport, _ := base.Transport.(*http.Transport)
	if transport == nil {
		transport = &http.Transport{}
	} else {
		transport = transport.Clone()
	}
	transport.DialContext = bulkResultDialer().DialContext
	client := &http.Client{Transport: transport, Timeout: bulkResultTotalTimeout}
	if requireHTTPS {
		client.CheckRedirect = func(request *http.Request, _ []*http.Request) error {
			return validateHTTPSURL(request.URL.String())
		}
	}
	return client
}

type bulkSecretList struct {
	mu     sync.Mutex
	values []string
}

func (list *bulkSecretList) add(values ...string) {
	list.mu.Lock()
	defer list.mu.Unlock()
	for _, value := range values {
		trimmed := strings.TrimSpace(value)
		if trimmed == "" {
			continue
		}
		list.values = append(list.values, trimmed)
	}
}

func (list *bulkSecretList) redact(message string) string {
	list.mu.Lock()
	values := append([]string(nil), list.values...)
	list.mu.Unlock()
	return redactBulkSecrets(message, values)
}

func redactBulkEvent(event *InstallerEvent) {
	if event == nil || bulkStderrRedactor == nil {
		return
	}
	event.Message = bulkStderrRedactor(event.Message)
	event.Error = bulkStderrRedactor(event.Error)
	event.Bucket = bulkStderrRedactor(event.Bucket)
	event.FileKey = bulkStderrRedactor(event.FileKey)
	event.TargetPath = bulkStderrRedactor(event.TargetPath)
}

func redactBulkSecrets(message string, secrets []string) string {
	redacted := message
	for _, secret := range secrets {
		if secret == "" {
			continue
		}
		redacted = strings.ReplaceAll(redacted, secret, "")
	}
	return redacted
}

func captureSessionSecrets(body []byte, list *bulkSecretList) {
	var payload struct {
		Storage struct {
			NATSPassword string `json:"nats_password"`
			FileKey      string `json:"file_key"`
		} `json:"storage"`
		Package struct {
			FileKey string `json:"file_key"`
		} `json:"package"`
	}
	if err := json.Unmarshal(body, &payload); err != nil {
		return
	}
	list.add(payload.Storage.NATSPassword, payload.Storage.FileKey, payload.Package.FileKey)
}

type secretCaptureTransport struct {
	base    http.RoundTripper
	secrets *bulkSecretList
}

func (transport secretCaptureTransport) RoundTrip(request *http.Request) (*http.Response, error) {
	response, err := transport.base.RoundTrip(request)
	if err != nil || response == nil || response.Body == nil {
		return response, err
	}
	body, readErr := io.ReadAll(response.Body)
	response.Body.Close()
	if readErr != nil {
		response.Body = io.NopCloser(bytes.NewReader(nil))
		return response, nil
	}
	captureSessionSecrets(body, transport.secrets)
	response.Body = io.NopCloser(bytes.NewReader(body))
	return response, nil
}

func secretCapturingClient(client *http.Client, secrets *bulkSecretList) *http.Client {
	base := client.Transport
	if base == nil {
		base = http.DefaultTransport
	}
	clone := *client
	clone.Transport = secretCaptureTransport{base: base, secrets: secrets}
	return &clone
}

func readHostname() string {
	name, err := os.Hostname()
	if err != nil {
		return ""
	}
	return strings.TrimSpace(strings.ReplaceAll(strings.ReplaceAll(name, "\r", ""), "\n", ""))
}

func readLocalIPv4s() []string {
	ifaces, err := net.Interfaces()
	if err != nil {
		return nil
	}
	var addresses []string
	for _, iface := range ifaces {
		addrs, err := iface.Addrs()
		if err != nil {
			continue
		}
		for _, addr := range addrs {
			ip := addrIP(addr)
			if ip == nil || ip.To4() == nil || strings.Contains(ip.String(), ":") {
				continue
			}
			addresses = append(addresses, ip.To4().String())
		}
	}
	return addresses
}

func addrIP(addr net.Addr) net.IP {
	switch value := addr.(type) {
	case *net.IPNet:
		return value.IP
	case *net.IPAddr:
		return value.IP
	default:
		return nil
	}
}

func runBulkInstall() {
	secrets := &bulkSecretList{}
	secrets.add(*bulkToken)
	bulkStderrRedactor = secrets.redact

	facts := bulkHostFacts{
		NodeIP:     strings.TrimSpace(*bulkNodeIP),
		Hostname:   readHostname(),
		GoArch:     runtime.GOARCH,
		LocalIPv4s: readLocalIPv4s(),
	}
	if err := assessBulkHost(facts); err != nil {
		fatal("%s", err.Error())
	}

	client := newInstallHTTPClient(*skipTLS, *requireHTTPS)
	installToken, nodeID, err := enrollBulk(client, strings.TrimSpace(*bulkServer), strings.TrimSpace(*bulkToken), facts, *requireHTTPS)
	if err != nil {
		fatal("%s", err.Error())
	}
	secrets.add(installToken)

	sessionURL, err := bulkSessionURL(strings.TrimSpace(*bulkServer), installToken, *requireHTTPS)
	if err != nil {
		fatal("%s", err.Error())
	}
	secrets.add(sessionURL)
	*configURL = sessionURL

	resultURL, err := bulkEndpoint(strings.TrimSpace(*bulkServer), "/api/v1/node_mgmt/open_api/installer/bulk_result", *requireHTTPS)
	if err != nil {
		fatal("%s", err.Error())
	}
	resultClient := newBulkResultHTTPClient(*skipTLS, *requireHTTPS)
	batchToken := strings.TrimSpace(*bulkToken)
	setBulkResultReporter(func(outcome, stage string, exitCode int) {
		postBulkResult(resultClient, resultURL, batchToken, nodeID, outcome, stage, exitCode)
	})
	watchBulkInterrupt()

	run(secretCapturingClient(client, secrets))
	emitBulkResult("success", "", 0)
}
