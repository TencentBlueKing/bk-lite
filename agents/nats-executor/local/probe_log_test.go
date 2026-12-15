package local

import (
	"encoding/json"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

func TestReadProbeLogCompiledDirs(t *testing.T) {
	t.Setenv("PROBE_LOG_DIR", "/tmp/not-the-log-dir")
	sidecar, beats := probeLogDirsForOS(runtime.GOOS)
	if probeLogDir != sidecar || probeLogBeatsRoot != beats {
		t.Fatalf("compiled dirs = %q %q, want %q %q", probeLogDir, probeLogBeatsRoot, sidecar, beats)
	}
	linuxSidecar, linuxBeats := probeLogDirsForOS("linux")
	if linuxSidecar != "/opt/fusion-collectors/log" || linuxBeats != "/opt/fusion-collectors/log" {
		t.Fatalf("linux dirs = %q %q", linuxSidecar, linuxBeats)
	}
	winSidecar, winBeats := probeLogDirsForOS("windows")
	if winSidecar != `C:\fusion-collectors\logs` || winBeats != `C:\fusion-collectors\log` {
		t.Fatalf("windows dirs = %q %q", winSidecar, winBeats)
	}
	otherSidecar, otherBeats := probeLogDirsForOS("darwin")
	if otherSidecar != "" || otherBeats != "" {
		t.Fatalf("non-node dirs = %q %q", otherSidecar, otherBeats)
	}
	if strings.Contains(probeLogDir, "not-the-log-dir") || strings.Contains(probeLogBeatsRoot, "not-the-log-dir") {
		t.Fatal("log dir followed the environment")
	}
}

func TestSubscribeReadProbeLogUsesInstanceSubject(t *testing.T) {
	sub := &stubSubscriber{}
	if err := subscribeReadProbeLog(sub, stringPointer("node-1")); err != nil {
		t.Fatalf("subscribe: %v", err)
	}
	if sub.subject != "local.read_probe_log.node-1" || sub.handler == nil {
		t.Fatalf("subscription = %+v", sub)
	}
}

func TestReadProbeLogRejectsInvalidRequests(t *testing.T) {
	dir := t.TempDir()
	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	cases := []string{
		`{"args":[{"collector":"NodeExporter","configuration_ids":["cfg"],"minutes":15}],"kwargs":{}}`,
		`{"args":[{"collector":"Exporter","configuration_ids":["cfg"],"minutes":15}],"kwargs":{}}`,
		`{"args":[{"collector":"filebeat","configuration_ids":["cfg"],"minutes":15}],"kwargs":{}}`,
		`{"args":[{"collector":"telegraf","configuration_ids":["cfg"],"minutes":15}],"kwargs":{}}`,
		`{"args":[{"collector":"Telegraf","configuration_ids":["cfg"],"minutes":61}],"kwargs":{}}`,
		`{"args":[{"collector":"Telegraf","configuration_ids":["cfg"],"minutes":0}],"kwargs":{}}`,
		`{"args":[{"collector":"Telegraf","configuration_ids":[],"minutes":15}],"kwargs":{}}`,
		`{"args":[{"collector":"Telegraf","configuration_ids":["a","b","c","d","e","f"],"minutes":15}],"kwargs":{}}`,
		`{"args":[{"collector":"Telegraf","configuration_ids":["../etc"],"minutes":15}],"kwargs":{}}`,
		`{"args":[{"collector":"Telegraf","configuration_ids":["bad.id"],"minutes":15}],"kwargs":{}}`,
		`{"args":[{"collector":"Telegraf","configuration_ids":["cfg"],"minutes":15,"path":"/tmp"}],"kwargs":{}}`,
		`{"args":[],"kwargs":{}}`,
		`not-json`,
	}
	longID := strings.Repeat("a", 101)
	cases = append(cases, `{"args":[{"collector":"Telegraf","configuration_ids":["`+longID+`"],"minutes":15}],"kwargs":{}}`)

	for _, body := range cases {
		resp, raw := callProbeLog(t, dir, body, now)
		if resp.Success || resp.Code != probeLogCodeInvalid {
			t.Fatalf("body %s => %+v", body, resp)
		}
		if strings.Contains(string(raw), `"result"`) {
			t.Fatalf("invalid response includes result: %s", raw)
		}
	}
}

func TestReadProbeLogAcceptsMinuteRange(t *testing.T) {
	dir := t.TempDir()
	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	for _, minutes := range []int{1, 10, 60} {
		resp, _ := callProbeLog(t, dir, probeRequest([]string{"cfg"}, minutes), now)
		if resp.Code != probeLogCodeNoFile {
			t.Fatalf("minutes %d => %+v", minutes, resp)
		}
	}
}

func TestReadProbeLogNoFile(t *testing.T) {
	dir := t.TempDir()
	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	writeProbeFile(t, dir, "Telegraf-cfg_stdout.log", "STDOUT_MARKER_SHOULD_NOT_APPEAR\n")
	writeProbeFile(t, dir, "Telegraf-cfg_stderr-old.log", probeLine(now.Add(-time.Minute), "E", "agent", "rotated-only"))
	resp, raw := callProbeLog(t, dir, probeRequest([]string{"cfg"}, 15), now)
	if resp.Success || resp.Code != probeLogCodeNoFile {
		t.Fatalf("response %+v", resp)
	}
	if strings.Contains(string(raw), "STDOUT_MARKER_SHOULD_NOT_APPEAR") || strings.Contains(string(raw), "rotated-only") {
		t.Fatalf("no_file response leaked file content: %s", raw)
	}
}

func TestReadProbeLogParsesFiltersAndMerges(t *testing.T) {
	dir := t.TempDir()
	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	windowStart := now.Add(-15 * time.Minute)
	lines := []string{
		probeLine(windowStart, "E", "outputs.nats", "boundary-start"),
		probeLine(windowStart.Add(-time.Nanosecond), "E", "outputs.nats", "before-window"),
		probeLine(now.Add(probeLogFutureSkew), "W", "inputs.cpu", "boundary-end"),
		probeLine(now.Add(probeLogFutureSkew+time.Nanosecond), "W", "inputs.cpu", "after-window"),
		probeLine(now.Add(-time.Minute), "E", "", "Error loading config files: missing"),
		probeLine(time.Date(2026, 12, 2, 15, 50, 0, 0, time.FixedZone("CST", 8*3600)), "E", "outputs.http", "zoned"),
		probeLine(now.Add(-2*time.Minute), "I", "agent", "INFO_ONLY_MARKER"),
		probeLine(now.Add(-2*time.Minute), "D", "agent", "DEBUG_ONLY_MARKER"),
		probeLine(now.Add(-3*time.Minute), "E", "outputs.nats", "continued"),
		"continued without a timestamp SECRET_CONTINUATION",
	}
	var repeated []string
	for i := 0; i < 120; i++ {
		repeated = append(repeated, probeLine(now.Add(-4*time.Minute), "E", "outputs.nats", "same-error"))
	}
	body := strings.Join(append(lines, repeated...), "\r\n") + "\r\n"
	writeProbeFile(t, dir, "Telegraf-cfg_stderr.log", body)
	writeProbeFile(t, dir, "Telegraf-cfg_stdout.log", "STDOUT_MARKER_SHOULD_NOT_APPEAR\n")

	resp, raw := callProbeLog(t, dir, probeRequest([]string{"cfg"}, 15), now)
	if !resp.Success || resp.Result == nil {
		t.Fatalf("response %+v raw %s", resp, raw)
	}
	text := string(raw)
	for _, hidden := range []string{"before-window", "after-window", "INFO_ONLY_MARKER", "DEBUG_ONLY_MARKER", "STDOUT_MARKER_SHOULD_NOT_APPEAR", "SECRET_CONTINUATION"} {
		if strings.Contains(text, hidden) {
			t.Fatalf("response contains %s: %s", hidden, text)
		}
	}
	byMessage := map[string]probeLogGroup{}
	for _, group := range resp.Result.Groups {
		byMessage[group.Message] = group
	}
	if byMessage["boundary-start"].Level != "E" || byMessage["boundary-end"].Level != "W" {
		t.Fatalf("window boundaries missing: %+v", resp.Result.Groups)
	}
	agent := byMessage["Error loading config files: missing"]
	if agent.Plugin != "agent" || agent.Level != "E" {
		t.Fatalf("agent line = %+v", agent)
	}
	if byMessage["zoned"].Plugin != "outputs.http" || byMessage["zoned"].LastAt != "2026-12-02T07:50:00Z" {
		t.Fatalf("zoned line = %+v", byMessage["zoned"])
	}
	same := byMessage["same-error"]
	if same.Count != 120 || same.Plugin != "outputs.nats" {
		t.Fatalf("merged count = %+v", same)
	}
	if byMessage["continued"].Count != 1 {
		t.Fatalf("continuation was merged: %+v", byMessage["continued"])
	}
	if resp.Result.CoveredFrom != windowStart.Format(time.RFC3339) {
		t.Fatalf("covered_from = %s, want window start %s", resp.Result.CoveredFrom, windowStart.Format(time.RFC3339))
	}
}

func TestReadProbeLogTruncatesToNewestFiftyGroups(t *testing.T) {
	dir := t.TempDir()
	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	var lines []string
	for i := 0; i < 51; i++ {
		lines = append(lines, probeLine(now.Add(-time.Duration(50-i)*time.Second), "E", "outputs.nats", "group-"+pad2(i)))
	}
	writeProbeFile(t, dir, "Telegraf-cfg_stderr.log", strings.Join(lines, "\n")+"\n")
	resp, raw := callProbeLog(t, dir, probeRequest([]string{"cfg"}, 15), now)
	if !resp.Success || resp.Result == nil || !resp.Result.Truncated || len(resp.Result.Groups) != 50 {
		t.Fatalf("response %+v raw %s", resp, raw)
	}
	if resp.Result.Groups[0].Message != "group-50" {
		t.Fatalf("newest group = %+v", resp.Result.Groups[0])
	}
	if resp.Result.Groups[49].Message != "group-01" {
		t.Fatalf("oldest kept group = %+v", resp.Result.Groups[49])
	}
	for _, group := range resp.Result.Groups {
		if group.Message == "group-00" {
			t.Fatal("oldest group was kept")
		}
	}
}

func TestReadProbeLogDropsPartialFirstLine(t *testing.T) {
	dir := t.TempDir()
	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	drop := probeLine(now.Add(-time.Minute), "E", "agent", "DROP_ME") + "\n"
	keep := probeLine(now.Add(-2*time.Minute), "E", "agent", "KEEP_ME") + "\n"
	tail := make([]byte, probeLogTailBytes)
	copy(tail, drop)
	copy(tail[len(drop):], keep)
	for i := len(drop) + len(keep); i < len(tail); i++ {
		tail[i] = 'C'
	}
	file := append(bytesRepeat('P', 64), tail...)
	writeProbeBytes(t, dir, "Telegraf-cfg_stderr.log", file)

	resp, raw := callProbeLog(t, dir, probeRequest([]string{"cfg"}, 15), now)
	if !resp.Success || resp.Result == nil {
		t.Fatalf("response %+v raw %s", resp, raw)
	}
	text := string(raw)
	if strings.Contains(text, "DROP_ME") {
		t.Fatalf("partial first line was kept: %s", text)
	}
	if len(resp.Result.Groups) != 1 || resp.Result.Groups[0].Message != "KEEP_ME" {
		t.Fatalf("groups = %+v", resp.Result.Groups)
	}
}

func TestReadProbeLogCoveredFrom(t *testing.T) {
	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	windowStart := now.Add(-15 * time.Minute)

	t.Run("covers the whole window", func(t *testing.T) {
		dir := t.TempDir()
		body := probeLine(windowStart.Add(-time.Hour), "I", "agent", "old-info") + "\n" +
			probeLine(now.Add(-time.Minute), "E", "outputs.nats", "recent") + "\n"
		writeProbeFile(t, dir, "Telegraf-cfg_stderr.log", body)
		resp, _ := callProbeLog(t, dir, probeRequest([]string{"cfg"}, 15), now)
		if resp.Result == nil || resp.Result.CoveredFrom != windowStart.Format(time.RFC3339) {
			t.Fatalf("covered_from = %+v", resp.Result)
		}
	})

	t.Run("file starts after the window", func(t *testing.T) {
		dir := t.TempDir()
		started := now.Add(-5 * time.Minute)
		body := probeLine(started, "E", "agent", "restarted") + "\n"
		writeProbeFile(t, dir, "Telegraf-cfg_stderr.log", body)
		resp, _ := callProbeLog(t, dir, probeRequest([]string{"cfg"}, 15), now)
		if resp.Result == nil || resp.Result.CoveredFrom != started.Format(time.RFC3339) {
			t.Fatalf("covered_from = %+v", resp.Result)
		}
	})

	t.Run("no timestamp", func(t *testing.T) {
		dir := t.TempDir()
		writeProbeFile(t, dir, "Telegraf-cfg_stderr.log", "not a telegraf line\n")
		resp, _ := callProbeLog(t, dir, probeRequest([]string{"cfg"}, 15), now)
		if resp.Result == nil || resp.Result.CoveredFrom != now.Format(time.RFC3339) || len(resp.Result.Groups) != 0 {
			t.Fatalf("response %+v", resp.Result)
		}
	})
}

func TestReadProbeLogSkipsSymlinksAndUsesNewestRotated(t *testing.T) {
	dir := t.TempDir()
	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	target := filepath.Join(dir, "secret-target.log")
	if err := os.WriteFile(target, []byte(probeLine(now.Add(-time.Minute), "E", "agent", "SYMLINK_SECRET")+"\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, filepath.Join(dir, "Telegraf-linked_stderr.log")); err != nil {
		t.Fatal(err)
	}

	current := probeLine(now.Add(-2*time.Minute), "E", "outputs.nats", "from-current") + "\n"
	writeProbeFile(t, dir, "Telegraf-cfg_stderr.log", current)
	writeProbeFile(t, dir, "Telegraf-cfg_stderr-old.log", probeLine(now.Add(-3*time.Minute), "E", "outputs.nats", "OLD_ROTATED")+"\n")
	writeProbeFile(t, dir, "Telegraf-cfg_stderr-new.log", probeLine(now.Add(-4*time.Minute), "W", "outputs.nats", "NEW_ROTATED")+"\n")
	oldTime := time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC)
	newTime := time.Date(2026, 12, 2, 1, 0, 0, 0, time.UTC)
	if err := os.Chtimes(filepath.Join(dir, "Telegraf-cfg_stderr-old.log"), oldTime, oldTime); err != nil {
		t.Fatal(err)
	}
	if err := os.Chtimes(filepath.Join(dir, "Telegraf-cfg_stderr-new.log"), newTime, newTime); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, filepath.Join(dir, "Telegraf-cfg_stderr-link.log")); err != nil {
		t.Fatal(err)
	}
	if err := os.Chtimes(filepath.Join(dir, "Telegraf-cfg_stderr-link.log"), newTime.Add(time.Hour), newTime.Add(time.Hour)); err != nil {
		t.Fatal(err)
	}

	resp, raw := callProbeLog(t, dir, probeRequest([]string{"cfg", "linked"}, 15), now)
	if !resp.Success || resp.Result == nil {
		t.Fatalf("response %+v raw %s", resp, raw)
	}
	text := string(raw)
	if strings.Contains(text, "SYMLINK_SECRET") || strings.Contains(text, "OLD_ROTATED") {
		t.Fatalf("unexpected file content: %s", text)
	}
	found := map[string]bool{}
	for _, group := range resp.Result.Groups {
		found[group.Message] = true
	}
	if !found["from-current"] || !found["NEW_ROTATED"] {
		t.Fatalf("groups = %+v", resp.Result.Groups)
	}
	if resp.Result.Files != 2 {
		t.Fatalf("files = %d", resp.Result.Files)
	}
	if resp.Result.CoveredFrom != now.Add(-2*time.Minute).Format(time.RFC3339) {
		t.Fatalf("rotated file changed covered_from: %s", resp.Result.CoveredFrom)
	}
}

func TestReadProbeLogTruncatesMessageBeforeMerge(t *testing.T) {
	dir := t.TempDir()
	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	prefix := strings.Repeat("a", 1022)
	body := probeLine(now.Add(-time.Minute), "E", "agent", prefix+"XYZ") + "\n" +
		probeLine(now.Add(-2*time.Minute), "E", "agent", prefix+"QRS") + "\n" +
		probeLine(now.Add(-3*time.Minute), "W", "agent", strings.Repeat("b", 1024)) + "\n"
	writeProbeFile(t, dir, "Telegraf-cfg_stderr.log", body)
	resp, _ := callProbeLog(t, dir, probeRequest([]string{"cfg"}, 15), now)
	if resp.Result == nil || len(resp.Result.Groups) != 2 {
		t.Fatalf("groups = %+v", resp.Result)
	}
	for _, group := range resp.Result.Groups {
		if len(group.Message) > probeLogMaxMessageByte {
			t.Fatalf("message longer than 1KB: %d", len(group.Message))
		}
		if strings.HasPrefix(group.Message, "a") {
			if group.Count != 2 || !strings.HasSuffix(group.Message, "…") {
				t.Fatalf("merged truncated message = %+v", group)
			}
		}
		if strings.HasPrefix(group.Message, "b") && strings.Contains(group.Message, "…") {
			t.Fatalf("exact 1KB message was truncated: %d %q", len(group.Message), group.Message[len(group.Message)-4:])
		}
	}
}

func callProbeLog(t *testing.T, dir, body string, now time.Time) (probeLogResponse, []byte) {
	t.Helper()
	raw := handleReadProbeLog([]byte(body), "node-1", dir, now)
	var resp probeLogResponse
	if err := json.Unmarshal(raw, &resp); err != nil {
		t.Fatalf("unmarshal %v body %s", err, raw)
	}
	return resp, raw
}

func probeRequest(ids []string, minutes int) string {
	return probeRequestNamed("Telegraf", ids, minutes)
}

func probeRequestNamed(collector string, ids []string, minutes int) string {
	payload := map[string]any{
		"collector":         collector,
		"configuration_ids": ids,
		"minutes":           minutes,
	}
	encoded, _ := json.Marshal(payload)
	return `{"args":[` + string(encoded) + `],"kwargs":{}}`
}

func callProbeLogNamed(t *testing.T, dir, collector string, ids []string, minutes int, now time.Time) (probeLogResponse, []byte) {
	t.Helper()
	return callProbeLog(t, dir, probeRequestNamed(collector, ids, minutes), now)
}

func probeLine(at time.Time, level, plugin, message string) string {
	stamp := at.Format(time.RFC3339Nano)
	if plugin == "" {
		return stamp + " " + level + "! " + message
	}
	return stamp + " " + level + "! [" + plugin + "] " + message
}

func writeProbeFile(t *testing.T, dir, name, body string) {
	t.Helper()
	writeProbeBytes(t, dir, name, []byte(body))
}

func writeProbeBytes(t *testing.T, dir, name string, body []byte) {
	t.Helper()
	if err := os.WriteFile(filepath.Join(dir, name), body, 0o644); err != nil {
		t.Fatal(err)
	}
}

func bytesRepeat(b byte, n int) []byte {
	out := make([]byte, n)
	for i := range out {
		out[i] = b
	}
	return out
}

func pad2(n int) string {
	if n < 10 {
		return "0" + string(rune('0'+n))
	}
	return string(rune('0'+n/10)) + string(rune('0'+n%10))
}
