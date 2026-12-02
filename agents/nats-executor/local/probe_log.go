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
	"strings"
	"time"
	"unicode/utf8"

	"github.com/nats-io/nats.go"

	"nats-executor/logger"
)

const (
	probeLogCollector      = "Telegraf"
	probeLogTailBytes      = 256 * 1024
	probeLogMaxMessageByte = 1024
	probeLogMaxGroups      = 50
	probeLogFutureSkew     = 60 * time.Second
	probeLogCodeInvalid    = "invalid_request"
	probeLogCodeNoFile     = "no_file"
	probeLogCodeReadFailed = "read_failed"
)

var (
	probeLogConfigIDPattern = regexp.MustCompile(`^[A-Za-z0-9_-]{1,100}$`)
	probeLogLinePattern     = regexp.MustCompile(`^(\S+)\s+([EW])!\s+(?:\[([^\]]+)\]\s*)?(.*)$`)
	subscribeReadProbeLogFn = subscribeReadProbeLog
)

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
	return handleReadProbeLog(data, instanceID, probeLogDir, time.Now())
}

func handleReadProbeLog(data []byte, instanceID, dir string, now time.Time) []byte {
	started := time.Now()
	req, ok := decodeProbeLogRequest(data)
	if !ok {
		logProbeLogFailure(instanceID, probeLogCodeInvalid, started)
		return marshalProbeLogFailure(instanceID, probeLogCodeInvalid, "invalid request")
	}
	result, code, errText := readProbeLog(dir, req, now)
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
	if req.Collector != probeLogCollector {
		return probeLogRequest{}, false
	}
	switch req.Minutes {
	case 5, 15, 30, 60:
	default:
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

func readProbeLog(dir string, req probeLogRequest, now time.Time) (*probeLogResult, string, string) {
	if dir == "" {
		return nil, probeLogCodeReadFailed, "failed to read stderr log"
	}
	readAt := now.UTC()
	windowStart := readAt.Add(-time.Duration(req.Minutes) * time.Minute)
	windowEnd := readAt.Add(probeLogFutureSkew)

	var texts []probeLogText
	for _, id := range req.ConfigurationIDs {
		currentName := fmt.Sprintf("Telegraf-%s_stderr.log", id)
		currentPath, err := pathWithin(dir, currentName)
		if err != nil {
			return nil, probeLogCodeReadFailed, "failed to read stderr log"
		}
		kind, err := classifyRegularFile(currentPath)
		if err != nil {
			return nil, probeLogCodeReadFailed, "failed to read stderr log"
		}
		if kind != fileRegular {
			continue
		}
		currentText, err := readTail(currentPath, probeLogTailBytes)
		if err != nil {
			return nil, probeLogCodeReadFailed, "failed to read stderr log"
		}
		texts = append(texts, probeLogText{text: currentText, current: true})

		rotatedPath, found, err := newestRotated(dir, id)
		if err != nil {
			return nil, probeLogCodeReadFailed, "failed to read stderr log"
		}
		if !found {
			continue
		}
		rotatedText, err := readTail(rotatedPath, probeLogTailBytes)
		if err != nil {
			return nil, probeLogCodeReadFailed, "failed to read stderr log"
		}
		texts = append(texts, probeLogText{text: rotatedText, current: false})
	}
	if !hasCurrent(texts) {
		return nil, probeLogCodeNoFile, "stderr log not found"
	}

	groups, earliest, truncated := mergeProbeLines(texts, windowStart, windowEnd)
	covered := readAt
	if !earliest.IsZero() {
		if earliest.Before(windowStart) {
			covered = windowStart
		} else {
			covered = earliest.UTC()
		}
	}
	return &probeLogResult{
		ReadAt:      readAt.Format(time.RFC3339),
		WindowStart: windowStart.Format(time.RFC3339),
		CoveredFrom: covered.UTC().Format(time.RFC3339),
		Files:       len(texts),
		Truncated:   truncated,
		Groups:      groups,
	}, "", ""
}

type probeLogText struct {
	text    string
	current bool
}

func hasCurrent(texts []probeLogText) bool {
	for _, item := range texts {
		if item.current {
			return true
		}
	}
	return false
}

func mergeProbeLines(texts []probeLogText, windowStart, windowEnd time.Time) ([]probeLogGroup, time.Time, bool) {
	grouped := map[string]*probeGroupAcc{}
	var earliest time.Time
	for _, item := range texts {
		for _, line := range strings.Split(item.text, "\n") {
			line = strings.TrimRight(line, "\r")
			if line == "" {
				continue
			}
			if stamp, ok := leadingTimestamp(line); ok && item.current {
				if earliest.IsZero() || stamp.Before(earliest) {
					earliest = stamp
				}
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
			message := truncateProbeMessage(match[4])
			key := match[2] + "\x00" + plugin + "\x00" + message
			acc := grouped[key]
			if acc == nil {
				grouped[key] = &probeGroupAcc{
					level:   match[2],
					plugin:  plugin,
					message: message,
					count:   1,
					first:   stamp,
					last:    stamp,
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
		return ordered[i].message < ordered[j].message
	})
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
	return groups, earliest, truncated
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

func newestRotated(dir, configID string) (string, bool, error) {
	prefix := fmt.Sprintf("Telegraf-%s_stderr-", configID)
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
