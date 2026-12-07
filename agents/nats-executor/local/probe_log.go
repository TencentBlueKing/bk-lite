package local

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/nats-io/nats.go"

	"nats-executor/logger"
)

const (
	probeLogTailBytes      = 256 * 1024
	probeLogMaxMessageByte = 1024
	probeLogMaxGroups      = 50
	probeLogFutureSkew     = 60 * time.Second
	probeLogCodeInvalid    = "invalid_request"
	probeLogCodeNoFile     = "no_file"
	probeLogCodeReadFailed = "read_failed"
	beatsTimeLayout        = "2006-01-02T15:04:05.000Z0700"
	vectorTimeLayout       = "2006-01-02T15:04:05.000000Z"
	ansibleTimeLayout      = "2006-01-02 15:04:05,000"
)

var (
	probeLogConfigIDPattern = regexp.MustCompile(`^[A-Za-z0-9_-]{1,100}$`)
	probeLogLinePattern     = regexp.MustCompile(`^(\S+)\s+([EW])!\s+(?:\[([^\]]+)\]\s*)?(.*)$`)
	vectorLinePattern       = regexp.MustCompile(`^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z) (ERROR| WARN| INFO|DEBUG|TRACE) (.*)$`)
	vectorSpanPrefix        = regexp.MustCompile(`^(?:[^:\s{]+(?:\{[^}]*\})?:)+ (.*)$`)
	ansibleLinePattern      = regexp.MustCompile(`^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}) ([A-Z]+) \[ansible-executor\] (.*)$`)
	otelLinePattern         = regexp.MustCompile(`^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}(?:Z|[+-]\d{4}))\t(debug|info|warn|error|dpanic|panic|fatal)\t([^\t]+)\t([^\t]*)(?:\t(\{.*\}))?$`)
	subscribeReadProbeLogFn = subscribeReadProbeLog
)

func probeLogDirsForOS(goos string) (string, string) {
	switch goos {
	case "linux":
		return "/opt/fusion-collectors/log", "/opt/fusion-collectors/log"
	case "windows":
		return `C:\fusion-collectors\logs`, `C:\fusion-collectors\log`
	default:
		return "", ""
	}
}

func probeLogFamily(collector string) string {
	switch collector {
	case "Telegraf":
		return "telegraf"
	case "Filebeat", "Auditbeat", "Packetbeat", "Winlogbeat":
		return "beats"
	case "Vector":
		return "vector"
	case "Ansible-Executor":
		return "ansible"
	case "NATS-Executor":
		return "nats"
	case "OTel-Collector":
		return "otel"
	case "Snmptrapd":
		return "snmp"
	default:
		return ""
	}
}

type probeLogRequest struct {
	Collector        string   `json:"collector"`
	ConfigurationIDs []string `json:"configuration_ids"`
	Minutes          int      `json:"minutes"`
}

type probeLogGroup struct {
	Level   string `json:"level"`
	Plugin  string `json:"plugin"`
	Message string `json:"message"`
	Count   int    `json:"count"`
	FirstAt string `json:"first_at"`
	LastAt  string `json:"last_at"`
}

type probeLogResult struct {
	ReadAt      string          `json:"read_at"`
	WindowStart string          `json:"window_start"`
	CoveredFrom string          `json:"covered_from"`
	Files       int             `json:"files"`
	Truncated   bool            `json:"truncated"`
	Groups      []probeLogGroup `json:"groups"`
}

type probeLogResponse struct {
	Success    bool            `json:"success"`
	InstanceID string          `json:"instance_id"`
	Result     *probeLogResult `json:"result,omitempty"`
	Code       string          `json:"code,omitempty"`
	Error      string          `json:"error,omitempty"`
}

type probeGroupAcc struct {
	level   string
	plugin  string
	message string
	count   int
	first   time.Time
	last    time.Time
	startup bool
}

type probeRecord struct {
	level   string
	plugin  string
	message string
	at      time.Time
	startup bool
}

type probeParsed struct {
	records  []probeRecord
	coverage []time.Time
}

type probeSource struct {
	text     string
	current  bool
	kind     string
	coverage bool
}

func subscribeReadProbeLog(sub subscriber, instanceID *string) error {
	subject := fmt.Sprintf("local.read_probe_log.%s", *instanceID)
	logger.Infof("[Probe Log Subscribe] Instance: %s, Subscribing to subject: %s", *instanceID, subject)
	_, err := sub.Subscribe(subject, func(msg *nats.Msg) {
		respondReadProbeLogMessage(natsInboundMsg{msg}, msg.Data, *instanceID)
	})
	return err
}

func SubscribeReadProbeLog(nc *nats.Conn, instanceID *string) {
	if err := subscribeReadProbeLogFn(nc, instanceID); err != nil {
		logger.Errorf("[Probe Log Subscribe] Instance: %s, Failed to subscribe: %v", *instanceID, err)
	}
}

func respondReadProbeLogMessage(msg responseMsg, data []byte, instanceID string) bool {
	response := handleReadProbeLogMessage(data, instanceID)
	if err := msg.Respond(response); err != nil {
		logger.Errorf("event=read_probe_log_failed instance_id=%s error_type=respond", instanceID)
		return false
	}
	return true
}

func handleReadProbeLogMessage(data []byte, instanceID string) []byte {
	return handleReadProbeLogAt(data, instanceID, probeLogDir, probeLogBeatsRoot, time.Now())
}

func handleReadProbeLog(data []byte, instanceID, dir string, now time.Time) []byte {
	return handleReadProbeLogAt(data, instanceID, dir, dir, now)
}

func handleReadProbeLogAt(data []byte, instanceID, sidecarDir, beatsRoot string, now time.Time) []byte {
	started := time.Now()
	req, ok := decodeProbeLogRequest(data)
	if !ok {
		logProbeLogFailure(instanceID, probeLogCodeInvalid, started)
		return marshalProbeLogFailure(instanceID, probeLogCodeInvalid, "invalid request")
	}
	result, code, errText := readProbeLog(sidecarDir, beatsRoot, req, now)
	if code != "" {
		logProbeLogFailure(instanceID, code, started)
		return marshalProbeLogFailure(instanceID, code, errText)
	}
	body, err := json.Marshal(probeLogResponse{
		Success:    true,
		InstanceID: instanceID,
		Result:     result,
	})
	if err != nil {
		logProbeLogFailure(instanceID, probeLogCodeReadFailed, started)
		return marshalProbeLogFailure(instanceID, probeLogCodeReadFailed, "failed to read stderr log")
	}
	logger.Infof(
		"event=read_probe_log instance_id=%s minutes=%d files=%d groups=%d duration_ms=%d",
		instanceID,
		req.Minutes,
		result.Files,
		len(result.Groups),
		time.Since(started).Milliseconds(),
	)
	return body
}

func logProbeLogFailure(instanceID, errorType string, started time.Time) {
	logger.Errorf(
		"event=read_probe_log_failed instance_id=%s error_type=%s duration_ms=%d",
		instanceID,
		errorType,
		time.Since(started).Milliseconds(),
	)
}

func marshalProbeLogFailure(instanceID, code, message string) []byte {
	body, err := json.Marshal(probeLogResponse{
		Success:    false,
		InstanceID: instanceID,
		Code:       code,
		Error:      message,
	})
	if err != nil {
		return []byte(`{"success":false,"code":"read_failed","error":"failed to read stderr log"}`)
	}
	return body
}

func decodeProbeLogRequest(data []byte) (probeLogRequest, bool) {
	var envelope struct {
		Args []json.RawMessage `json:"args"`
	}
	if err := json.Unmarshal(data, &envelope); err != nil || len(envelope.Args) == 0 {
		return probeLogRequest{}, false
	}
	decoder := json.NewDecoder(bytes.NewReader(envelope.Args[0]))
	decoder.DisallowUnknownFields()
	var req probeLogRequest
	if err := decoder.Decode(&req); err != nil {
		return probeLogRequest{}, false
	}
	if probeLogFamily(req.Collector) == "" {
		return probeLogRequest{}, false
	}
	if req.Minutes < 1 || req.Minutes > 60 {
		return probeLogRequest{}, false
	}
	if len(req.ConfigurationIDs) < 1 || len(req.ConfigurationIDs) > 5 {
		return probeLogRequest{}, false
	}
	seen := make(map[string]struct{}, len(req.ConfigurationIDs))
	for _, id := range req.ConfigurationIDs {
		if !probeLogConfigIDPattern.MatchString(id) {
			return probeLogRequest{}, false
		}
		if _, dup := seen[id]; dup {
			return probeLogRequest{}, false
		}
		seen[id] = struct{}{}
	}
	return req, true
}

func readProbeLog(sidecar, beatsRoot string, req probeLogRequest, now time.Time) (*probeLogResult, string, string) {
	if sidecar == "" {
		return nil, probeLogCodeReadFailed, "failed to read stderr log"
	}
	readAt := now.UTC()
	windowStart := readAt.Add(-time.Duration(req.Minutes) * time.Minute)
	windowEnd := readAt.Add(probeLogFutureSkew)

	files, code, errText := collectProbeFiles(sidecar, beatsRoot, req)
	if code != "" {
		return nil, code, errText
	}

	var records []probeRecord
	var coverage []time.Time
	for _, file := range files {
		parsed := parseProbeFile(req.Collector, file, windowStart, windowEnd)
		records = append(records, parsed.records...)
		if file.coverage {
			coverage = append(coverage, parsed.coverage...)
		}
	}
	groups, truncated, allStartup := mergeProbeRecords(records, readAt)
	covered := coveredFrom(readAt, windowStart, coverage)
	if allStartup {
		covered = windowStart
	}
	return &probeLogResult{
		ReadAt:      readAt.Format(time.RFC3339),
		WindowStart: windowStart.Format(time.RFC3339),
		CoveredFrom: covered.UTC().Format(time.RFC3339),
		Files:       len(files),
		Truncated:   truncated,
		Groups:      groups,
	}, "", ""
}

func coveredFrom(readAt, windowStart time.Time, coverage []time.Time) time.Time {
	earliest := earliestTime(coverage)
	if earliest.IsZero() {
		return readAt
	}
	if earliest.Before(windowStart) {
		return windowStart
	}
	return earliest.UTC()
}

func earliestTime(stamps []time.Time) time.Time {
	var earliest time.Time
	for _, stamp := range stamps {
		if stamp.IsZero() {
			continue
		}
		if earliest.IsZero() || stamp.Before(earliest) {
			earliest = stamp
		}
	}
	return earliest
}

func collectProbeFiles(sidecar, beatsRoot string, req probeLogRequest) ([]probeSource, string, string) {
	switch probeLogFamily(req.Collector) {
	case "telegraf", "vector", "ansible", "otel":
		files, err := readSidecarStreams(sidecar, req.Collector, req.ConfigurationIDs, "stderr")
		if err != nil {
			return nil, probeLogCodeReadFailed, "failed to read stderr log"
		}
		if !anyCurrent(files) {
			return nil, probeLogCodeNoFile, "stderr log not found"
		}
		markCurrentCoverage(files)
		return files, "", ""
	case "snmp":
		stdout, err := readSidecarStreams(sidecar, req.Collector, req.ConfigurationIDs, "stdout")
		if err != nil {
			return nil, probeLogCodeReadFailed, "failed to read stderr log"
		}
		if !anyCurrent(stdout) {
			return nil, probeLogCodeNoFile, "stderr log not found"
		}
		return stdout, "", ""
	case "nats":
		stdout, err := readSidecarStreams(sidecar, req.Collector, req.ConfigurationIDs, "stdout")
		if err != nil {
			return nil, probeLogCodeReadFailed, "failed to read stderr log"
		}
		stderr, err := readSidecarStreams(sidecar, req.Collector, req.ConfigurationIDs, "stderr")
		if err != nil {
			return nil, probeLogCodeReadFailed, "failed to read stderr log"
		}
		if !anyCurrent(stdout) && !anyCurrent(stderr) {
			return nil, probeLogCodeNoFile, "stderr log not found"
		}
		markCurrentCoverage(stdout)
		return append(stdout, stderr...), "", ""
	case "beats":
		if beatsRoot == "" {
			return nil, probeLogCodeReadFailed, "failed to read stderr log"
		}
		ndjson, err := readBeatsNdjson(beatsRoot, req.Collector)
		if err != nil {
			return nil, probeLogCodeReadFailed, "failed to read stderr log"
		}
		stderr, err := readSidecarStreams(sidecar, req.Collector, req.ConfigurationIDs, "stderr")
		if err != nil {
			return nil, probeLogCodeReadFailed, "failed to read stderr log"
		}
		if len(ndjson) == 0 && !anyCurrent(stderr) {
			return nil, probeLogCodeNoFile, "stderr log not found"
		}
		if len(ndjson) > 0 {
			markCurrentCoverage(ndjson)
		} else {
			markCurrentCoverage(stderr)
		}
		return append(ndjson, stderr...), "", ""
	default:
		return nil, probeLogCodeInvalid, "invalid request"
	}
}

func markCurrentCoverage(files []probeSource) {
	for i := range files {
		files[i].coverage = files[i].current
	}
}

func anyCurrent(files []probeSource) bool {
	for _, file := range files {
		if file.current {
			return true
		}
	}
	return false
}

func parseProbeFile(collector string, file probeSource, windowStart, windowEnd time.Time) probeParsed {
	switch collector {
	case "Telegraf":
		return parseTelegraf(file.text, windowStart, windowEnd)
	case "Filebeat", "Auditbeat", "Packetbeat", "Winlogbeat":
		if file.kind == "ndjson" {
			return parseBeatsNdjson(file.text, windowStart, windowEnd)
		}
		return parseBeatsStderr(file.text)
	case "Vector":
		return parseVector(file.text, windowStart, windowEnd)
	case "Ansible-Executor":
		return parseAnsible(file.text, windowStart, windowEnd)
	case "NATS-Executor":
		if file.kind == "stdout" {
			return parseNATSSlog(file.text, windowStart, windowEnd)
		}
		return parseNATSPanic(file.text)
	case "OTel-Collector":
		return parseOTel(file.text, windowStart, windowEnd)
	case "Snmptrapd":
		return parseSnmptrapd(file.text)
	default:
		return probeParsed{}
	}
}

func parseTelegraf(text string, windowStart, windowEnd time.Time) probeParsed {
	var parsed probeParsed
	for _, line := range splitProbeLines(text) {
		if line == "" {
			continue
		}
		if stamp, ok := leadingTimestamp(line); ok {
			parsed.coverage = append(parsed.coverage, stamp)
		}
		match := probeLogLinePattern.FindStringSubmatch(line)
		if match == nil {
			continue
		}
		stamp, err := time.Parse(time.RFC3339, match[1])
		if err != nil || stamp.Before(windowStart) || stamp.After(windowEnd) {
			continue
		}
		plugin := match[3]
		if plugin == "" {
			plugin = "agent"
		}
		parsed.records = append(parsed.records, probeRecord{
			level:   match[2],
			plugin:  plugin,
			message: truncateProbeMessage(match[4]),
			at:      stamp,
		})
	}
	return parsed
}

func parseBeatsNdjson(text string, windowStart, windowEnd time.Time) probeParsed {
	var parsed probeParsed
	for _, line := range splitProbeLines(text) {
		if line == "" {
			continue
		}
		obj, ok := decodeBeatsObject(line)
		if !ok {
			continue
		}
		rawTime, ok := jsonString(obj, "@timestamp")
		if !ok {
			continue
		}
		stamp, err := time.Parse(beatsTimeLayout, rawTime)
		if err != nil {
			continue
		}
		parsed.coverage = append(parsed.coverage, stamp)
		levelName, ok := jsonString(obj, "log.level")
		if !ok {
			continue
		}
		level, keep := beatsLevel(levelName)
		if !keep || stamp.Before(windowStart) || stamp.After(windowEnd) {
			continue
		}
		message, ok := jsonString(obj, "message")
		if !ok {
			continue
		}
		parsed.records = append(parsed.records, probeRecord{
			level:   level,
			plugin:  beatsPlugin(obj),
			message: truncateProbeMessage(message),
			at:      stamp,
		})
	}
	return parsed
}

func parseBeatsStderr(text string) probeParsed {
	var parsed probeParsed
	for _, line := range splitProbeLines(text) {
		if line == "" {
			continue
		}
		if stamp, ok := leadingBeatsTimestamp(line); ok {
			parsed.coverage = append(parsed.coverage, stamp)
		}
		if strings.HasPrefix(line, "Exiting:") {
			parsed.records = append(parsed.records, probeRecord{
				level:   "E",
				plugin:  "agent",
				message: truncateProbeMessage(line),
				startup: true,
			})
		}
	}
	return parsed
}

func parseVector(text string, windowStart, windowEnd time.Time) probeParsed {
	var parsed probeParsed
	for _, line := range splitProbeLines(text) {
		if line == "" {
			continue
		}
		match := vectorLinePattern.FindStringSubmatch(line)
		if match == nil {
			continue
		}
		stamp, err := time.Parse(vectorTimeLayout, match[1])
		if err != nil {
			continue
		}
		parsed.coverage = append(parsed.coverage, stamp)
		level, keep := vectorLevel(match[2])
		target, message, ok := splitVectorBody(match[3])
		if !ok || !keep || stamp.Before(windowStart) || stamp.After(windowEnd) {
			continue
		}
		parsed.records = append(parsed.records, probeRecord{
			level:   level,
			plugin:  target,
			message: truncateProbeMessage(message),
			at:      stamp,
		})
	}
	return parsed
}

func parseAnsible(text string, windowStart, windowEnd time.Time) probeParsed {
	lines := splitProbeLines(text)
	if crash, ok := ansibleCrash(lines); ok {
		return probeParsed{records: []probeRecord{crash}}
	}
	var parsed probeParsed
	var current *probeRecord
	flush := func() {
		if current == nil {
			return
		}
		current.message = truncateProbeMessage(current.message)
		parsed.records = append(parsed.records, *current)
		current = nil
	}
	for _, line := range lines {
		if match := ansibleLinePattern.FindStringSubmatch(line); match != nil {
			flush()
			stamp, err := time.ParseInLocation(ansibleTimeLayout, match[1], time.Local)
			if err != nil {
				continue
			}
			parsed.coverage = append(parsed.coverage, stamp)
			level, keep := ansibleMappedLevel(match[2])
			if !keep || stamp.Before(windowStart) || stamp.After(windowEnd) {
				continue
			}
			current = &probeRecord{
				level:   level,
				plugin:  "ansible-executor",
				message: match[3],
				at:      stamp,
			}
			continue
		}
		if current != nil {
			current.message += "\n" + line
		}
	}
	flush()
	return parsed
}

func parseNATSSlog(text string, windowStart, windowEnd time.Time) probeParsed {
	var parsed probeParsed
	for _, line := range splitProbeLines(text) {
		if line == "" {
			continue
		}
		stamp, levelName, message, ok := parseSlogRecord(line)
		if !ok {
			continue
		}
		parsed.coverage = append(parsed.coverage, stamp)
		level, keep := natsLevel(levelName)
		if !keep || stamp.Before(windowStart) || stamp.After(windowEnd) {
			continue
		}
		parsed.records = append(parsed.records, probeRecord{
			level:   level,
			plugin:  "nats-executor",
			message: truncateProbeMessage(message),
			at:      stamp,
		})
	}
	return parsed
}

func parseNATSPanic(text string) probeParsed {
	lines := splitProbeLines(text)
	start := -1
	for i, line := range lines {
		if strings.HasPrefix(line, "panic:") {
			start = i
			break
		}
	}
	if start < 0 {
		return probeParsed{}
	}
	message := strings.TrimRight(strings.Join(lines[start:], "\n"), "\n")
	if message == "" {
		return probeParsed{}
	}
	return probeParsed{records: []probeRecord{{
		level:   "E",
		plugin:  "nats-executor",
		message: truncateProbeMessage(message),
		startup: true,
	}}}
}

func parseOTel(text string, windowStart, windowEnd time.Time) probeParsed {
	var parsed probeParsed
	for _, line := range splitProbeLines(text) {
		if line == "" {
			continue
		}
		match := otelLinePattern.FindStringSubmatch(line)
		if match == nil {
			continue
		}
		stamp, err := time.Parse(beatsTimeLayout, match[1])
		if err != nil {
			continue
		}
		parsed.coverage = append(parsed.coverage, stamp)
		level, keep := otelLevel(match[2])
		if !keep || stamp.Before(windowStart) || stamp.After(windowEnd) {
			continue
		}
		parsed.records = append(parsed.records, probeRecord{
			level:   level,
			plugin:  otelPlugin(match[3], match[5]),
			message: truncateProbeMessage(otelMessage(match[4], match[5])),
			at:      stamp,
		})
	}
	return parsed
}

func otelLevel(field string) (string, bool) {
	switch field {
	case "warn":
		return "W", true
	case "error", "dpanic", "panic", "fatal":
		return "E", true
	default:
		return "", false
	}
}

func otelPlugin(caller, rawJSON string) string {
	if id := otelJSONString(rawJSON, "otelcol.component.id"); id != "" {
		return id
	}
	if id := otelJSONString(rawJSON, "id"); id != "" {
		return id
	}
	name := caller
	if idx := strings.Index(name, "/"); idx >= 0 {
		name = name[:idx]
	}
	if idx := strings.Index(name, "@"); idx >= 0 {
		name = name[:idx]
	}
	if name == "" {
		return "otelcol"
	}
	return name
}

func otelMessage(message, rawJSON string) string {
	detail := otelJSONString(rawJSON, "error")
	if detail == "" || strings.Contains(message, detail) {
		return message
	}
	if message == "" {
		return detail
	}
	return message + ": " + detail
}

func otelJSONString(raw, key string) string {
	if raw == "" {
		return ""
	}
	var obj map[string]any
	if err := json.Unmarshal([]byte(raw), &obj); err != nil {
		return ""
	}
	value, ok := obj[key].(string)
	if !ok {
		return ""
	}
	return value
}

func parseSnmptrapd(text string) probeParsed {
	var parsed probeParsed
	for _, line := range splitProbeLines(text) {
		level, ok := snmptrapdLevel(line)
		if !ok {
			continue
		}
		parsed.records = append(parsed.records, probeRecord{
			level:   level,
			plugin:  "snmptrapd",
			message: truncateProbeMessage(line),
			startup: true,
		})
	}
	return parsed
}

func snmptrapdLevel(line string) (string, bool) {
	switch {
	case strings.HasPrefix(line, "Warning:"):
		return "W", true
	case strings.HasPrefix(line, "MIB search path:"),
		strings.Contains(line, "Cannot find module ("),
		strings.Contains(line, "couldn't open "),
		strings.Contains(line, ": At line "):
		return "E", true
	default:
		return "", false
	}
}

func beatsLevel(field string) (string, bool) {
	switch field {
	case "error":
		return "E", true
	case "warn":
		return "W", true
	default:
		return "", false
	}
}

func beatsPlugin(obj map[string]any) string {
	if loggerName, ok := jsonString(obj, "log.logger"); ok && loggerName != "" {
		return loggerName
	}
	if service, ok := jsonString(obj, "service.name"); ok && service != "" {
		return service
	}
	return "agent"
}

func vectorLevel(field string) (string, bool) {
	switch field {
	case "ERROR":
		return "E", true
	case " WARN":
		return "W", true
	default:
		return "", false
	}
}

// tracing 把 span 写成 target 前面的「名字:」或「名字{字段}:」。
// 只有后面仍是「target: 正文」，并且 span 带字段、多个 span 粘在一起，或 target 含「::」时才剥掉前缀。
func splitVectorBody(rest string) (string, string, bool) {
	body := rest
	if match := vectorSpanPrefix.FindStringSubmatch(rest); match != nil && strings.Contains(match[1], ": ") {
		prefix := strings.TrimSuffix(rest[:len(rest)-len(match[1])], " ")
		targetPart := match[1]
		if idx := strings.Index(match[1], ": "); idx > 0 {
			targetPart = match[1][:idx]
		}
		if strings.Contains(prefix, "{") || strings.Count(prefix, ":") > 1 || strings.Contains(targetPart, "::") {
			body = match[1]
		}
	}
	idx := strings.Index(body, ": ")
	if idx <= 0 {
		return "", "", false
	}
	return body[:idx], body[idx+2:], true
}

func ansibleMappedLevel(field string) (string, bool) {
	switch field {
	case "WARNING":
		return "W", true
	case "ERROR", "CRITICAL":
		return "E", true
	default:
		return "", false
	}
}

func ansibleCrash(lines []string) (probeRecord, bool) {
	for _, line := range lines {
		if ansibleLinePattern.MatchString(line) {
			return probeRecord{}, false
		}
	}
	last := -1
	for i := len(lines) - 1; i >= 0; i-- {
		if strings.TrimSpace(lines[i]) != "" {
			last = i
			break
		}
	}
	if last < 0 || !strings.Contains(lines[last], "Failed to execute script") {
		return probeRecord{}, false
	}
	exception := ""
	for i := last - 1; i >= 0; i-- {
		if ansibleTracebackNoise(lines[i]) {
			continue
		}
		exception = strings.TrimSpace(lines[i])
		break
	}
	message := lines[last]
	if exception != "" {
		message = exception + "\n" + lines[last]
	}
	return probeRecord{
		level:   "E",
		plugin:  "ansible-executor",
		message: truncateProbeMessage(message),
		startup: true,
	}, true
}

func ansibleTracebackNoise(line string) bool {
	if strings.TrimSpace(line) == "" {
		return true
	}
	if strings.HasPrefix(line, " ") || strings.HasPrefix(line, "\t") {
		return true
	}
	trimmed := strings.TrimSpace(line)
	return strings.HasPrefix(trimmed, "Traceback (most recent call last):") ||
		strings.HasPrefix(trimmed, "During handling of the above exception") ||
		strings.HasPrefix(trimmed, "The above exception was the direct cause")
}

func natsLevel(field string) (string, bool) {
	switch field {
	case "ERROR":
		return "E", true
	case "WARN":
		return "W", true
	default:
		return "", false
	}
}

func parseSlogRecord(line string) (time.Time, string, string, bool) {
	fields, ok := parseSlogFields(line)
	if !ok {
		return time.Time{}, "", "", false
	}
	rawTime, ok := fields["time"]
	if !ok {
		return time.Time{}, "", "", false
	}
	stamp, err := time.Parse(time.RFC3339Nano, rawTime)
	if err != nil {
		return time.Time{}, "", "", false
	}
	level, ok := fields["level"]
	if !ok {
		return time.Time{}, "", "", false
	}
	message, ok := fields["msg"]
	if !ok {
		return time.Time{}, "", "", false
	}
	return stamp, level, message, true
}

func parseSlogFields(line string) (map[string]string, bool) {
	fields := map[string]string{}
	i := 0
	for i < len(line) {
		for i < len(line) && (line[i] == ' ' || line[i] == '\t') {
			i++
		}
		if i >= len(line) {
			break
		}
		eq := strings.IndexByte(line[i:], '=')
		if eq <= 0 {
			return nil, false
		}
		key := line[i : i+eq]
		if strings.ContainsAny(key, " \t") {
			return nil, false
		}
		i += eq + 1
		if i >= len(line) {
			if _, exists := fields[key]; !exists {
				fields[key] = ""
			}
			break
		}
		if line[i] == '"' {
			value, next, ok := unquoteGoString(line[i:])
			if !ok {
				return nil, false
			}
			if _, exists := fields[key]; !exists {
				fields[key] = value
			}
			i += next
			continue
		}
		end := i
		for end < len(line) && line[end] != ' ' && line[end] != '\t' {
			end++
		}
		if _, exists := fields[key]; !exists {
			fields[key] = line[i:end]
		}
		i = end
	}
	return fields, true
}

func unquoteGoString(value string) (string, int, bool) {
	if value == "" || value[0] != '"' {
		return "", 0, false
	}
	escaped := false
	for i := 1; i < len(value); i++ {
		if escaped {
			escaped = false
			continue
		}
		if value[i] == '\\' {
			escaped = true
			continue
		}
		if value[i] == '"' {
			text, err := strconv.Unquote(value[:i+1])
			if err != nil {
				return "", 0, false
			}
			return text, i + 1, true
		}
	}
	return "", 0, false
}

func decodeBeatsObject(line string) (map[string]any, bool) {
	decoder := json.NewDecoder(strings.NewReader(line))
	var obj map[string]any
	if err := decoder.Decode(&obj); err != nil {
		return nil, false
	}
	var extra json.RawMessage
	if err := decoder.Decode(&extra); err != io.EOF {
		return nil, false
	}
	return obj, true
}

func jsonString(obj map[string]any, key string) (string, bool) {
	value, ok := obj[key]
	if !ok || value == nil {
		return "", false
	}
	text, ok := value.(string)
	return text, ok
}

func leadingBeatsTimestamp(line string) (time.Time, bool) {
	field := line
	if idx := strings.IndexAny(line, " \t"); idx >= 0 {
		field = line[:idx]
	}
	stamp, err := time.Parse(beatsTimeLayout, field)
	if err != nil {
		return time.Time{}, false
	}
	return stamp, true
}

func mergeProbeRecords(records []probeRecord, readAt time.Time) ([]probeLogGroup, bool, bool) {
	grouped := map[string]*probeGroupAcc{}
	for _, rec := range records {
		stamp := rec.at
		flag := "0"
		if rec.startup {
			stamp = readAt
			flag = "1"
		}
		key := rec.level + "\x00" + rec.plugin + "\x00" + rec.message + "\x00" + flag
		acc := grouped[key]
		if acc == nil {
			grouped[key] = &probeGroupAcc{
				level:   rec.level,
				plugin:  rec.plugin,
				message: rec.message,
				count:   1,
				first:   stamp,
				last:    stamp,
				startup: rec.startup,
			}
			continue
		}
		acc.count++
		if stamp.Before(acc.first) {
			acc.first = stamp
		}
		if stamp.After(acc.last) {
			acc.last = stamp
		}
	}

	ordered := make([]*probeGroupAcc, 0, len(grouped))
	for _, acc := range grouped {
		ordered = append(ordered, acc)
	}
	sort.Slice(ordered, func(i, j int) bool {
		if !ordered[i].last.Equal(ordered[j].last) {
			return ordered[i].last.After(ordered[j].last)
		}
		if ordered[i].level != ordered[j].level {
			return ordered[i].level < ordered[j].level
		}
		if ordered[i].plugin != ordered[j].plugin {
			return ordered[i].plugin < ordered[j].plugin
		}
		if ordered[i].message != ordered[j].message {
			return ordered[i].message < ordered[j].message
		}
		return !ordered[i].startup && ordered[j].startup
	})
	allStartup := len(ordered) > 0
	for _, acc := range ordered {
		if !acc.startup {
			allStartup = false
			break
		}
	}
	truncated := len(ordered) > probeLogMaxGroups
	if truncated {
		ordered = ordered[:probeLogMaxGroups]
	}
	groups := make([]probeLogGroup, 0, len(ordered))
	for _, acc := range ordered {
		groups = append(groups, probeLogGroup{
			Level:   acc.level,
			Plugin:  acc.plugin,
			Message: acc.message,
			Count:   acc.count,
			FirstAt: acc.first.UTC().Format(time.RFC3339),
			LastAt:  acc.last.UTC().Format(time.RFC3339),
		})
	}
	return groups, truncated, allStartup
}

func leadingTimestamp(line string) (time.Time, bool) {
	field := line
	if idx := strings.IndexAny(line, " \t"); idx >= 0 {
		field = line[:idx]
	}
	stamp, err := time.Parse(time.RFC3339, field)
	if err != nil {
		return time.Time{}, false
	}
	return stamp, true
}

func truncateProbeMessage(message string) string {
	if len(message) <= probeLogMaxMessageByte {
		return message
	}
	const ellipsis = "…"
	budget := probeLogMaxMessageByte - len(ellipsis)
	if budget < 0 {
		return ellipsis
	}
	cut := budget
	for cut > 0 && !utf8.RuneStart(message[cut]) {
		cut--
	}
	return message[:cut] + ellipsis
}

func splitProbeLines(text string) []string {
	if text == "" {
		return nil
	}
	raw := strings.Split(text, "\n")
	lines := make([]string, 0, len(raw))
	for _, line := range raw {
		lines = append(lines, strings.TrimRight(line, "\r"))
	}
	for len(lines) > 0 && lines[len(lines)-1] == "" {
		lines = lines[:len(lines)-1]
	}
	return lines
}

const (
	fileMissing = iota
	fileRegular
	fileSkipped
)

func classifyRegularFile(path string) (int, error) {
	info, err := os.Lstat(path)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return fileMissing, nil
		}
		return 0, err
	}
	if info.Mode()&os.ModeSymlink != 0 || !info.Mode().IsRegular() {
		return fileSkipped, nil
	}
	return fileRegular, nil
}

func readSidecarStreams(dir, collector string, ids []string, stream string) ([]probeSource, error) {
	var out []probeSource
	for _, id := range ids {
		currentName := fmt.Sprintf("%s-%s_%s.log", collector, id, stream)
		currentPath, err := pathWithin(dir, currentName)
		if err != nil {
			return nil, err
		}
		kind, err := classifyRegularFile(currentPath)
		if err != nil {
			return nil, err
		}
		if kind != fileRegular {
			continue
		}
		currentText, err := readTail(currentPath, probeLogTailBytes)
		if err != nil {
			return nil, err
		}
		out = append(out, probeSource{text: currentText, current: true, kind: stream})

		rotatedPath, found, err := newestRotated(dir, fmt.Sprintf("%s-%s_%s-", collector, id, stream))
		if err != nil {
			return nil, err
		}
		if !found {
			continue
		}
		rotatedText, err := readTail(rotatedPath, probeLogTailBytes)
		if err != nil {
			return nil, err
		}
		out = append(out, probeSource{text: rotatedText, current: false, kind: stream})
	}
	return out, nil
}

func readBeatsNdjson(root, collector string) ([]probeSource, error) {
	name := strings.ToLower(collector)
	dir := filepath.Join(root, name)
	entries, err := os.ReadDir(dir)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return nil, nil
		}
		return nil, err
	}
	type candidate struct {
		path string
		name string
		mod  time.Time
	}
	var matched []candidate
	for _, entry := range entries {
		fileName := entry.Name()
		if !beatsNdjsonName(name, fileName) {
			continue
		}
		full, err := pathWithin(dir, fileName)
		if err != nil {
			continue
		}
		info, err := os.Lstat(full)
		if err != nil {
			if errors.Is(err, os.ErrNotExist) {
				continue
			}
			return nil, err
		}
		if info.Mode()&os.ModeSymlink != 0 || !info.Mode().IsRegular() {
			continue
		}
		matched = append(matched, candidate{path: full, name: fileName, mod: info.ModTime()})
	}
	sort.Slice(matched, func(i, j int) bool {
		if !matched[i].mod.Equal(matched[j].mod) {
			return matched[i].mod.After(matched[j].mod)
		}
		return matched[i].name > matched[j].name
	})
	limit := len(matched)
	if limit > 2 {
		limit = 2
	}
	var out []probeSource
	for i := 0; i < limit; i++ {
		text, err := readTail(matched[i].path, probeLogTailBytes)
		if err != nil {
			return nil, err
		}
		out = append(out, probeSource{text: text, current: i == 0, kind: "ndjson"})
	}
	return out, nil
}

func beatsNdjsonName(collectorLower, fileName string) bool {
	prefix := collectorLower + "-"
	if !strings.HasPrefix(fileName, prefix) || !strings.HasSuffix(fileName, ".ndjson") {
		return false
	}
	middle := strings.TrimSuffix(strings.TrimPrefix(fileName, prefix), ".ndjson")
	date := middle
	if dash := strings.IndexByte(middle, '-'); dash >= 0 {
		date = middle[:dash]
		seq := middle[dash+1:]
		if seq == "" || strings.Contains(seq, "-") || !digitsOnly(seq) {
			return false
		}
	}
	return len(date) == 8 && digitsOnly(date)
}

func digitsOnly(value string) bool {
	if value == "" {
		return false
	}
	for _, r := range value {
		if r < '0' || r > '9' {
			return false
		}
	}
	return true
}

func newestRotated(dir, prefix string) (string, bool, error) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return "", false, nil
		}
		return "", false, err
	}
	var bestPath string
	var bestTime time.Time
	found := false
	for _, entry := range entries {
		name := entry.Name()
		if !strings.HasPrefix(name, prefix) || !strings.HasSuffix(name, ".log") {
			continue
		}
		full, err := pathWithin(dir, name)
		if err != nil {
			continue
		}
		info, err := os.Lstat(full)
		if err != nil {
			if errors.Is(err, os.ErrNotExist) {
				continue
			}
			return "", false, err
		}
		if info.Mode()&os.ModeSymlink != 0 || !info.Mode().IsRegular() {
			continue
		}
		mod := info.ModTime()
		if !found || mod.After(bestTime) || (mod.Equal(bestTime) && name > filepath.Base(bestPath)) {
			found = true
			bestPath = full
			bestTime = mod
		}
	}
	return bestPath, found, nil
}

func pathWithin(dir, name string) (string, error) {
	if name == "" || strings.ContainsAny(name, `/\`) {
		return "", errors.New("invalid file name")
	}
	root := filepath.Clean(dir)
	full := filepath.Join(root, name)
	rel, err := filepath.Rel(root, full)
	if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
		return "", errors.New("invalid file name")
	}
	return full, nil
}

func readTail(path string, maxBytes int64) (string, error) {
	file, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer file.Close()

	info, err := file.Stat()
	if err != nil {
		return "", err
	}
	offset := int64(0)
	if info.Size() > maxBytes {
		offset = info.Size() - maxBytes
	}
	if offset > 0 {
		if _, err := file.Seek(offset, io.SeekStart); err != nil {
			return "", err
		}
	}
	data, err := io.ReadAll(io.LimitReader(file, maxBytes))
	if err != nil {
		return "", err
	}
	text := string(data)
	if offset > 0 {
		if idx := strings.IndexByte(text, '\n'); idx >= 0 {
			text = text[idx+1:]
		} else {
			text = ""
		}
	}
	return text, nil
}
