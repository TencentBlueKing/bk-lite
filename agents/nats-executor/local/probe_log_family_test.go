package local

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestReadProbeLogAcceptsExtendedCollectors(t *testing.T) {
	dir := t.TempDir()
	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	names := []string{"Filebeat", "Auditbeat", "Packetbeat", "Winlogbeat", "Vector", "Ansible-Executor", "NATS-Executor", "OTel-Collector", "Snmptrapd"}
	for _, name := range names {
		resp, raw := callProbeLogNamed(t, dir, name, []string{"cfg"}, 15, now)
		if resp.Success || resp.Code != probeLogCodeNoFile {
			t.Fatalf("%s => %+v raw %s", name, resp, raw)
		}
	}
}

func TestReadProbeLogBeatsWithoutRootFails(t *testing.T) {
	dir := t.TempDir()
	writeProbeFile(t, dir, "Filebeat-cfg_stderr.log", "Exiting: should-not-read\n")
	raw := handleReadProbeLogAt([]byte(probeRequestNamed("Filebeat", []string{"cfg"}, 15)), "node-1", dir, "", time.Now())
	if strings.Contains(string(raw), "should-not-read") {
		t.Fatalf("empty beats root still read stderr: %s", raw)
	}
	var resp probeLogResponse
	if err := json.Unmarshal(raw, &resp); err != nil {
		t.Fatal(err)
	}
	if resp.Success || resp.Code != probeLogCodeReadFailed {
		t.Fatalf("response %+v", resp)
	}
}

func TestReadProbeLogBeats(t *testing.T) {
	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	windowStart := now.Add(-15 * time.Minute)

	t.Run("ndjson rules", func(t *testing.T) {
		dir := t.TempDir()
		current := strings.Join([]string{
			beatsJSON("info", "2026-12-02T07:46:00.000Z", "input", "filebeat", "INFO_ONLY_MARKER"),
			beatsJSON("error", "2026-12-02T07:50:00.000Z", "input.filestream", "filebeat", "from-z"),
			beatsJSON("warn", "2026-12-02T15:51:00.000+0800", "", "filebeat", "from-offset"),
			beatsJSON("error", "2026-12-02T07:52:00.000Z", "", "", "Exiting: config invalid"),
			beatsJSON("warn", "2026-12-02T07:53:00.000Z", "", "", "same-warn"),
			beatsJSON("warn", "2026-12-02T07:54:00.000Z", "", "", "same-warn"),
			beatsJSON("debug", "2026-12-02T07:56:00.000Z", "input", "filebeat", "DEBUG_ONLY"),
			`{"log.level":"error"`,
			beatsJSON("error", "2026-12-02T07:55:00.000Z", "", "", "TAIL_JUNK") + " trailing",
		}, "\n") + "\n"
		rotated := strings.Join([]string{
			beatsJSON("error", "2026-12-02T07:00:00.000Z", "", "", "OUTSIDE_WINDOW"),
			beatsJSON("warn", "2026-12-02T07:49:00.000Z", "rotate", "", "from-rotated"),
		}, "\n") + "\n"
		writeBeatsNDJSON(t, dir, "Filebeat", "filebeat-20261201.ndjson", beatsJSON("error", "2026-12-02T07:48:00.000Z", "", "", "OLD_NDJSON")+"\n")
		writeBeatsNDJSON(t, dir, "Filebeat", "filebeat-20261202.ndjson", rotated)
		currentPath := writeBeatsNDJSON(t, dir, "Filebeat", "filebeat-20261202-1.ndjson", current)
		newer := writeBeatsNDJSON(t, dir, "Filebeat", "filebeat-20261202.log", beatsJSON("error", "2026-12-02T07:57:00.000Z", "", "", "NEWER_NOT_NDJSON")+"\n")
		secret := filepath.Join(dir, "filebeat", "secret-target.txt")
		if err := os.WriteFile(secret, []byte(beatsJSON("error", "2026-12-02T07:58:00.000Z", "", "", "SYMLINK_SECRET")+"\n"), 0o644); err != nil {
			t.Fatal(err)
		}
		if err := os.Symlink(secret, filepath.Join(dir, "filebeat", "filebeat-20261203.ndjson")); err != nil {
			t.Fatal(err)
		}
		chtimes(t, filepath.Join(dir, "filebeat", "filebeat-20261201.ndjson"), time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC))
		chtimes(t, filepath.Join(dir, "filebeat", "filebeat-20261202.ndjson"), time.Date(2026, 12, 2, 1, 0, 0, 0, time.UTC))
		chtimes(t, currentPath, time.Date(2026, 12, 2, 2, 0, 0, 0, time.UTC))
		chtimes(t, newer, time.Date(2026, 12, 2, 3, 0, 0, 0, time.UTC))
		chtimes(t, secret, time.Date(2026, 12, 2, 4, 0, 0, 0, time.UTC))

		writeProbeFile(t, dir, "Filebeat-cfg-a_stderr.log", "stderr noise SECRET_STDERR\nExiting: config invalid\n")
		writeProbeFile(t, dir, "Filebeat-cfg-b_stderr.log", "Exiting: other config\n")
		writeProbeFile(t, dir, "Filebeat-cfg-a_stdout.log", "Exiting: STDOUT_EXIT\nSTDOUT_MARKER\n")

		resp, raw := callProbeLogNamed(t, dir, "Filebeat", []string{"cfg-a", "cfg-b"}, 15, now)
		if !resp.Success || resp.Result == nil {
			t.Fatalf("response %+v raw %s", resp, raw)
		}
		text := string(raw)
		for _, hidden := range []string{"INFO_ONLY_MARKER", "DEBUG_ONLY", "OUTSIDE_WINDOW", "OLD_NDJSON", "NEWER_NOT_NDJSON", "SYMLINK_SECRET", "TAIL_JUNK", "SECRET_STDERR", "STDOUT_EXIT", "STDOUT_MARKER"} {
			if strings.Contains(text, hidden) {
				t.Fatalf("response contains %s: %s", hidden, text)
			}
		}
		byMessage := map[string]probeLogGroup{}
		var exiting []probeLogGroup
		for _, group := range resp.Result.Groups {
			if group.Message == "Exiting: config invalid" {
				exiting = append(exiting, group)
				continue
			}
			byMessage[group.Message] = group
		}
		if byMessage["from-z"].Level != "E" || byMessage["from-z"].Plugin != "input.filestream" || byMessage["from-z"].LastAt != "2026-12-02T07:50:00Z" {
			t.Fatalf("from-z = %+v", byMessage["from-z"])
		}
		if byMessage["from-offset"].Level != "W" || byMessage["from-offset"].Plugin != "filebeat" || byMessage["from-offset"].LastAt != "2026-12-02T07:51:00Z" {
			t.Fatalf("from-offset = %+v", byMessage["from-offset"])
		}
		if byMessage["same-warn"].Count != 2 || byMessage["same-warn"].Plugin != "agent" {
			t.Fatalf("same-warn = %+v", byMessage["same-warn"])
		}
		if byMessage["from-rotated"].Plugin != "rotate" || byMessage["from-rotated"].Count != 1 {
			t.Fatalf("from-rotated = %+v", byMessage["from-rotated"])
		}
		if len(exiting) != 2 {
			t.Fatalf("exiting groups = %+v", exiting)
		}
		sawReadAt := false
		sawEvent := false
		for _, group := range exiting {
			if group.Level != "E" || group.Plugin != "agent" || group.Count != 1 {
				t.Fatalf("exiting group = %+v", group)
			}
			if group.FirstAt == now.Format(time.RFC3339) && group.LastAt == now.Format(time.RFC3339) {
				sawReadAt = true
			}
			if group.FirstAt == "2026-12-02T07:52:00Z" {
				sawEvent = true
			}
		}
		if !sawReadAt || !sawEvent {
			t.Fatalf("exiting times = %+v", exiting)
		}
		if byMessage["Exiting: other config"].FirstAt != now.Format(time.RFC3339) || byMessage["Exiting: other config"].Plugin != "agent" {
			t.Fatalf("other exiting = %+v", byMessage["Exiting: other config"])
		}
		if resp.Result.CoveredFrom != "2026-12-02T07:46:00Z" {
			t.Fatalf("covered_from = %s", resp.Result.CoveredFrom)
		}
		if resp.Result.Files != 4 {
			t.Fatalf("files = %d", resp.Result.Files)
		}
		if resp.Result.CoveredFrom == windowStart.Format(time.RFC3339) {
			t.Fatal("timed errors were treated as startup-only coverage")
		}
	})

	t.Run("other beats read their own directory once", func(t *testing.T) {
		for _, name := range []string{"Auditbeat", "Packetbeat", "Winlogbeat"} {
			dir := t.TempDir()
			writeBeatsNDJSON(t, dir, "Filebeat", "filebeat-20261202.ndjson", beatsJSON("error", "2026-12-02T07:50:00.000Z", "", "", "FILEBEAT_LEAK")+"\n")
			writeBeatsNDJSON(t, dir, name, strings.ToLower(name)+"-20261202.ndjson", beatsJSON("error", "2026-12-02T07:50:00.000Z", "own", "", "kept-"+name)+"\n")
			resp, raw := callProbeLogNamed(t, dir, name, []string{"cfg-a", "cfg-b"}, 15, now)
			if !resp.Success || resp.Result == nil || len(resp.Result.Groups) != 1 {
				t.Fatalf("%s response %+v raw %s", name, resp, raw)
			}
			group := resp.Result.Groups[0]
			if group.Message != "kept-"+name || group.Count != 1 || group.Plugin != "own" {
				t.Fatalf("%s group = %+v", name, group)
			}
			if strings.Contains(string(raw), "FILEBEAT_LEAK") {
				t.Fatalf("%s leaked filebeat: %s", name, raw)
			}
		}
	})

	t.Run("startup failure only", func(t *testing.T) {
		dir := t.TempDir()
		writeProbeFile(t, dir, "Filebeat-cfg_stderr.log", "Exiting: early failure\n")
		resp, raw := callProbeLogNamed(t, dir, "Filebeat", []string{"cfg"}, 1, now)
		if !resp.Success || resp.Result == nil || len(resp.Result.Groups) != 1 {
			t.Fatalf("response %+v raw %s", resp, raw)
		}
		group := resp.Result.Groups[0]
		if group.Level != "E" || group.Plugin != "agent" || group.Message != "Exiting: early failure" {
			t.Fatalf("group = %+v", group)
		}
		if group.FirstAt != now.Format(time.RFC3339) || group.LastAt != now.Format(time.RFC3339) {
			t.Fatalf("times = %+v", group)
		}
		if resp.Result.CoveredFrom != now.Add(-time.Minute).Format(time.RFC3339) {
			t.Fatalf("covered_from = %s", resp.Result.CoveredFrom)
		}
	})

	t.Run("info timestamps do not override startup coverage", func(t *testing.T) {
		dir := t.TempDir()
		writeBeatsNDJSON(t, dir, "Filebeat", "filebeat-20261202.ndjson", beatsJSON("info", "2026-12-02T07:50:00.000Z", "input", "", "INFO_ONLY_MARKER")+"\n")
		writeProbeFile(t, dir, "Filebeat-cfg_stderr.log", "Exiting: early failure\n")
		resp, raw := callProbeLogNamed(t, dir, "Filebeat", []string{"cfg"}, 15, now)
		if !resp.Success || resp.Result == nil || len(resp.Result.Groups) != 1 {
			t.Fatalf("response %+v raw %s", resp, raw)
		}
		if strings.Contains(string(raw), "INFO_ONLY_MARKER") {
			t.Fatalf("info leaked: %s", raw)
		}
		if resp.Result.CoveredFrom != windowStart.Format(time.RFC3339) {
			t.Fatalf("covered_from = %s", resp.Result.CoveredFrom)
		}
	})

	t.Run("stderr timestamp when ndjson is absent", func(t *testing.T) {
		dir := t.TempDir()
		writeProbeFile(t, dir, "Filebeat-cfg_stderr.log", "2026-12-02T07:50:00.000Z not an exiting line\n")
		resp, raw := callProbeLogNamed(t, dir, "Filebeat", []string{"cfg"}, 15, now)
		if !resp.Success || resp.Result == nil || len(resp.Result.Groups) != 0 {
			t.Fatalf("response %+v raw %s", resp, raw)
		}
		if resp.Result.CoveredFrom != "2026-12-02T07:50:00Z" {
			t.Fatalf("covered_from = %s", resp.Result.CoveredFrom)
		}
	})

	t.Run("no file", func(t *testing.T) {
		dir := t.TempDir()
		writeProbeFile(t, dir, "Filebeat-cfg_stdout.log", "STDOUT_MARKER\n")
		writeProbeFile(t, dir, "Filebeat-cfg_stderr-old.log", "Exiting: rotated-only\n")
		writeBeatsNDJSON(t, dir, "Filebeat", "filebeat.ndjson", beatsJSON("error", "2026-12-02T07:50:00.000Z", "", "", "BAD_NAME")+"\n")
		secret := filepath.Join(dir, "filebeat", "secret-target.txt")
		if err := os.WriteFile(secret, []byte("SYMLINK_SECRET\n"), 0o644); err != nil {
			t.Fatal(err)
		}
		if err := os.Symlink(secret, filepath.Join(dir, "filebeat", "filebeat-20261202.ndjson")); err != nil {
			t.Fatal(err)
		}
		resp, raw := callProbeLogNamed(t, dir, "Filebeat", []string{"cfg"}, 15, now)
		if resp.Success || resp.Code != probeLogCodeNoFile {
			t.Fatalf("response %+v raw %s", resp, raw)
		}
		if strings.Contains(string(raw), "STDOUT_MARKER") || strings.Contains(string(raw), "rotated-only") || strings.Contains(string(raw), "SYMLINK_SECRET") || strings.Contains(string(raw), "BAD_NAME") {
			t.Fatalf("no_file leaked content: %s", raw)
		}
	})
}

func TestReadProbeLogVector(t *testing.T) {
	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	dir := t.TempDir()
	current := strings.Join([]string{
		vectorLine("2026-12-02T07:46:00.000000Z", " INFO", "vector: INFO_ONLY_MARKER"),
		vectorLine("2026-12-02T07:50:00.317740Z", "ERROR", "checkout: vector::sinks::nats: publish failed"),
		vectorLine("2026-12-02T07:51:00.000000Z", " WARN", "vector::sources::file: file missing"),
		vectorLine("2026-12-02T07:52:00.100000Z", "ERROR", `source{component_id=demo component_kind="source"}: vector::internal_events::file: watch failed`),
		vectorLine("2026-12-02T07:53:00.000000Z", "ERROR", "vector: connection failed: timeout"),
		vectorLine("2026-12-02T07:54:00.000000Z", "ERROR", "vector::sources::file: kept line"),
		"SECRET_CONTINUATION",
		vectorLine("2026-12-02T07:55:00.000000Z", "DEBUG", "vector: DEBUG_ONLY"),
	}, "\n") + "\n"
	writeProbeFile(t, dir, "Vector-cfg_stderr.log", current)
	writeProbeFile(t, dir, "Vector-cfg_stderr-old.log", vectorLine("2026-12-02T06:00:00.000000Z", "ERROR", "vector::sources::file: OLD_ROTATED")+"\n")
	writeProbeFile(t, dir, "Vector-cfg_stderr-new.log", vectorLine("2026-12-02T07:49:00.000000Z", " WARN", "vector::sources::file: from-rotated")+"\n")
	chtimes(t, filepath.Join(dir, "Vector-cfg_stderr-old.log"), time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC))
	chtimes(t, filepath.Join(dir, "Vector-cfg_stderr-new.log"), time.Date(2026, 12, 2, 1, 0, 0, 0, time.UTC))
	target := filepath.Join(dir, "secret-target.log")
	if err := os.WriteFile(target, []byte(vectorLine("2026-12-02T07:50:00.000000Z", "ERROR", "vector: SYMLINK_SECRET")+"\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, filepath.Join(dir, "Vector-cfg_stderr-link.log")); err != nil {
		t.Fatal(err)
	}
	writeProbeFile(t, dir, "Vector-cfg_stdout.log", "STDOUT_MARKER\n")

	resp, raw := callProbeLogNamed(t, dir, "Vector", []string{"cfg"}, 15, now)
	if !resp.Success || resp.Result == nil {
		t.Fatalf("response %+v raw %s", resp, raw)
	}
	text := string(raw)
	for _, hidden := range []string{"INFO_ONLY_MARKER", "DEBUG_ONLY", "OLD_ROTATED", "SECRET_CONTINUATION", "SYMLINK_SECRET", "STDOUT_MARKER", "component_id=demo"} {
		if strings.Contains(text, hidden) {
			t.Fatalf("response contains %s: %s", hidden, text)
		}
	}
	byMessage := map[string]probeLogGroup{}
	for _, group := range resp.Result.Groups {
		byMessage[group.Message] = group
	}
	if byMessage["publish failed"].Plugin != "vector::sinks::nats" || byMessage["publish failed"].Level != "E" {
		t.Fatalf("span line = %+v", byMessage["publish failed"])
	}
	if byMessage["file missing"].Plugin != "vector::sources::file" || byMessage["file missing"].Level != "W" {
		t.Fatalf("warn line = %+v", byMessage["file missing"])
	}
	if byMessage["watch failed"].Plugin != "vector::internal_events::file" {
		t.Fatalf("field span = %+v", byMessage["watch failed"])
	}
	if byMessage["connection failed: timeout"].Plugin != "vector" {
		t.Fatalf("plain target = %+v", byMessage["connection failed: timeout"])
	}
	if byMessage["kept line"].Message != "kept line" {
		t.Fatalf("continuation merged: %+v", byMessage["kept line"])
	}
	if byMessage["from-rotated"].Level != "W" {
		t.Fatalf("rotated = %+v", byMessage["from-rotated"])
	}
	if resp.Result.CoveredFrom != "2026-12-02T07:46:00Z" {
		t.Fatalf("covered_from = %s", resp.Result.CoveredFrom)
	}
}

func TestReadProbeLogAnsible(t *testing.T) {
	previous := time.Local
	time.Local = time.FixedZone("probe-local", 8*3600)
	t.Cleanup(func() { time.Local = previous })

	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	windowStart := now.Add(-15 * time.Minute)

	t.Run("local time and continuations", func(t *testing.T) {
		dir := t.TempDir()
		current := strings.Join([]string{
			ansibleLine("2026-12-02 15:46:00,000", "INFO", "INFO_ONLY_MARKER"),
			"INFO_SECRET",
			ansibleLine("2026-12-02 15:50:00,123", "ERROR", "task failed"),
			"Traceback (most recent call last):",
			`  File "x.py", line 1, in <module>`,
			"ValueError: bad",
			ansibleLine("2026-12-02 15:51:00,000", "WARNING", "disk low"),
			ansibleLine("2026-12-02 15:52:00,000", "CRITICAL", "fatal"),
			ansibleLine("2026-12-02 15:53:00,000", "DEBUG", "DEBUG_ONLY"),
			"DEBUG_SECRET",
		}, "\n") + "\n"
		writeProbeFile(t, dir, "Ansible-Executor-cfg_stderr.log", current)
		writeProbeFile(t, dir, "Ansible-Executor-cfg_stderr-old.log", ansibleLine("2026-12-02 14:00:00,000", "ERROR", "OLD_OUTSIDE")+"\n")
		writeProbeFile(t, dir, "Ansible-Executor-cfg_stdout.log", "STDOUT_MARKER\n")

		resp, raw := callProbeLogNamed(t, dir, "Ansible-Executor", []string{"cfg"}, 15, now)
		if !resp.Success || resp.Result == nil {
			t.Fatalf("response %+v raw %s", resp, raw)
		}
		text := string(raw)
		for _, hidden := range []string{"INFO_ONLY_MARKER", "INFO_SECRET", "DEBUG_ONLY", "DEBUG_SECRET", "OLD_OUTSIDE", "STDOUT_MARKER"} {
			if strings.Contains(text, hidden) {
				t.Fatalf("response contains %s: %s", hidden, text)
			}
		}
		byMessage := map[string]probeLogGroup{}
		for _, group := range resp.Result.Groups {
			byMessage[group.Message] = group
		}
		wantTrace := "task failed\nTraceback (most recent call last):\n  File \"x.py\", line 1, in <module>\nValueError: bad"
		traced := byMessage[wantTrace]
		if traced.Level != "E" || traced.Plugin != "ansible-executor" || traced.LastAt != "2026-12-02T07:50:00Z" {
			t.Fatalf("traced = %+v groups %+v", traced, resp.Result.Groups)
		}
		if byMessage["disk low"].Level != "W" || byMessage["disk low"].Plugin != "ansible-executor" || byMessage["disk low"].LastAt != "2026-12-02T07:51:00Z" {
			t.Fatalf("warning = %+v", byMessage["disk low"])
		}
		if byMessage["fatal"].Level != "E" || byMessage["fatal"].LastAt != "2026-12-02T07:52:00Z" {
			t.Fatalf("critical = %+v", byMessage["fatal"])
		}
		if resp.Result.CoveredFrom != "2026-12-02T07:46:00Z" {
			t.Fatalf("covered_from = %s", resp.Result.CoveredFrom)
		}
	})

	t.Run("continuation is truncated after it is joined", func(t *testing.T) {
		dir := t.TempDir()
		body := ansibleLine("2026-12-02 15:50:00,000", "ERROR", "task failed") + "\n" + strings.Repeat("a", 2000) + "\n"
		writeProbeFile(t, dir, "Ansible-Executor-cfg_stderr.log", body)
		resp, _ := callProbeLogNamed(t, dir, "Ansible-Executor", []string{"cfg"}, 15, now)
		if resp.Result == nil || len(resp.Result.Groups) != 1 {
			t.Fatalf("groups = %+v", resp.Result)
		}
		message := resp.Result.Groups[0].Message
		if len(message) > probeLogMaxMessageByte || !strings.HasPrefix(message, "task failed\n") || !strings.HasSuffix(message, "…") {
			t.Fatalf("truncated message len=%d suffix=%q", len(message), message[len(message)-8:])
		}
		if strings.Count(message, "a") >= 2000 {
			t.Fatal("continuation was not truncated")
		}
	})

	t.Run("untimestamped crash", func(t *testing.T) {
		dir := t.TempDir()
		body := strings.Join([]string{
			"Traceback (most recent call last):",
			`  File "main.py", line 1, in <module>`,
			`    raise RuntimeError("missing config")`,
			"RuntimeError: missing config",
			"",
			"During handling of the above exception, another exception occurred:",
			"",
			"Traceback (most recent call last):",
			`  File "main.py", line 2, in <module>`,
			`    raise ValueError("second")`,
			"ValueError: second",
			"[PYI-99:ERROR] Failed to execute script 'ansible-executor' due to unhandled exception!",
		}, "\n") + "\n"
		writeProbeFile(t, dir, "Ansible-Executor-cfg_stderr.log", body)
		resp, raw := callProbeLogNamed(t, dir, "Ansible-Executor", []string{"cfg"}, 1, now)
		if !resp.Success || resp.Result == nil || len(resp.Result.Groups) != 1 {
			t.Fatalf("response %+v raw %s", resp, raw)
		}
		group := resp.Result.Groups[0]
		want := "ValueError: second\n[PYI-99:ERROR] Failed to execute script 'ansible-executor' due to unhandled exception!"
		if group.Level != "E" || group.Plugin != "ansible-executor" || group.Message != want {
			t.Fatalf("group = %+v", group)
		}
		if strings.Contains(group.Message, "RuntimeError") {
			t.Fatalf("kept an earlier exception: %s", group.Message)
		}
		if group.FirstAt != now.Format(time.RFC3339) || group.LastAt != now.Format(time.RFC3339) {
			t.Fatalf("times = %+v", group)
		}
		if resp.Result.CoveredFrom != now.Add(-time.Minute).Format(time.RFC3339) {
			t.Fatalf("covered_from = %s", resp.Result.CoveredFrom)
		}
	})

	t.Run("timed error keeps coverage when a crash is also present", func(t *testing.T) {
		dir := t.TempDir()
		writeProbeFile(t, dir, "Ansible-Executor-cfg_stderr.log", ansibleLine("2026-12-02 15:55:00,000", "ERROR", "timed-error")+"\n")
		writeProbeFile(t, dir, "Ansible-Executor-cfg_stderr-old.log", "[PYI-99:ERROR] Failed to execute script 'ansible-executor' due to unhandled exception!\nValueError: ignored\n")
		crash := strings.Join([]string{
			"RuntimeError: crashed",
			"[PYI-7:ERROR] Failed to execute script 'ansible-executor' due to unhandled exception!",
		}, "\n") + "\n"
		writeProbeFile(t, dir, "Ansible-Executor-cfg_stderr-new.log", crash)
		chtimes(t, filepath.Join(dir, "Ansible-Executor-cfg_stderr-old.log"), time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC))
		chtimes(t, filepath.Join(dir, "Ansible-Executor-cfg_stderr-new.log"), time.Date(2026, 12, 2, 1, 0, 0, 0, time.UTC))

		resp, raw := callProbeLogNamed(t, dir, "Ansible-Executor", []string{"cfg"}, 15, now)
		if !resp.Success || resp.Result == nil {
			t.Fatalf("response %+v raw %s", resp, raw)
		}
		foundTimed := false
		foundCrash := false
		for _, group := range resp.Result.Groups {
			if group.Message == "timed-error" {
				foundTimed = true
			}
			if group.Message == "RuntimeError: crashed\n[PYI-7:ERROR] Failed to execute script 'ansible-executor' due to unhandled exception!" {
				foundCrash = group.FirstAt == now.Format(time.RFC3339)
			}
		}
		if !foundTimed || !foundCrash {
			t.Fatalf("groups = %+v", resp.Result.Groups)
		}
		if strings.Contains(string(raw), "ValueError: ignored") {
			t.Fatalf("old rotated crash was read: %s", raw)
		}
		if resp.Result.CoveredFrom != "2026-12-02T07:55:00Z" {
			t.Fatalf("covered_from = %s, window %s", resp.Result.CoveredFrom, windowStart.Format(time.RFC3339))
		}
	})
}

func TestReadProbeLogNATS(t *testing.T) {
	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	windowStart := now.Add(-15 * time.Minute)

	t.Run("stdout slog and stderr panic", func(t *testing.T) {
		dir := t.TempDir()
		current := strings.Join([]string{
			`time=2026-12-02T15:46:00+08:00 level=INFO msg=INFO_ONLY_MARKER`,
			`time=2026-12-02T15:50:00.123+08:00 level=ERROR msg="quote \"x\" and \\ path" token="TOKEN_SHOULD_NOT_LEAK"`,
			`time=2026-12-02T07:51:00Z level=WARN msg=disk-low`,
			`time=2026-12-02T07:52:00Z level=DEBUG msg=DEBUG_ONLY`,
		}, "\n") + "\n"
		writeProbeFile(t, dir, "NATS-Executor-cfg_stdout.log", current)
		writeProbeFile(t, dir, "NATS-Executor-cfg_stdout-old.log", "time=2026-12-02T06:00:00Z level=ERROR msg=OLD_STDOUT\n")
		writeProbeFile(t, dir, "NATS-Executor-cfg_stdout-new.log", "time=2026-12-02T07:49:00Z level=WARN msg=from-rotated\n")
		chtimes(t, filepath.Join(dir, "NATS-Executor-cfg_stdout-old.log"), time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC))
		chtimes(t, filepath.Join(dir, "NATS-Executor-cfg_stdout-new.log"), time.Date(2026, 12, 2, 1, 0, 0, 0, time.UTC))
		target := filepath.Join(dir, "secret-target.log")
		if err := os.WriteFile(target, []byte("time=2026-12-02T07:50:00Z level=ERROR msg=SYMLINK_SECRET\n"), 0o644); err != nil {
			t.Fatal(err)
		}
		if err := os.Symlink(target, filepath.Join(dir, "NATS-Executor-cfg_stdout-link.log")); err != nil {
			t.Fatal(err)
		}
		writeProbeFile(t, dir, "Telegraf-cfg_stdout.log", "time=2026-12-02T07:50:00Z level=ERROR msg=TELEGRAF_STDOUT_SECRET\n")
		writeProbeFile(t, dir, "NATS-Executor-other_stdout.log", "time=2026-12-02T07:50:00Z level=ERROR msg=OTHER_CONFIG_SECRET\n")
		stderr := strings.Join([]string{
			`time=2026-12-02T07:50:00Z level=ERROR msg=STDERR_SLOG_SECRET`,
			"panic: nil pointer",
			"goroutine 1 [running]:",
			"main.main()",
			"\t/src/main.go:10 +0x20",
		}, "\n") + "\n"
		writeProbeFile(t, dir, "NATS-Executor-cfg_stderr.log", stderr)

		resp, raw := callProbeLogNamed(t, dir, "NATS-Executor", []string{"cfg"}, 15, now)
		if !resp.Success || resp.Result == nil {
			t.Fatalf("response %+v raw %s", resp, raw)
		}
		text := string(raw)
		for _, hidden := range []string{"INFO_ONLY_MARKER", "DEBUG_ONLY", "OLD_STDOUT", "TOKEN_SHOULD_NOT_LEAK", "SYMLINK_SECRET", "TELEGRAF_STDOUT_SECRET", "OTHER_CONFIG_SECRET", "STDERR_SLOG_SECRET"} {
			if strings.Contains(text, hidden) {
				t.Fatalf("response contains %s: %s", hidden, text)
			}
		}
		byMessage := map[string]probeLogGroup{}
		var panicGroup probeLogGroup
		for _, group := range resp.Result.Groups {
			if strings.HasPrefix(group.Message, "panic:") {
				panicGroup = group
				continue
			}
			byMessage[group.Message] = group
		}
		quoted := byMessage[`quote "x" and \ path`]
		if quoted.Level != "E" || quoted.Plugin != "nats-executor" || quoted.LastAt != "2026-12-02T07:50:00Z" {
			t.Fatalf("quoted = %+v groups %+v", quoted, resp.Result.Groups)
		}
		if byMessage["disk-low"].Level != "W" || byMessage["disk-low"].Plugin != "nats-executor" {
			t.Fatalf("warn = %+v", byMessage["disk-low"])
		}
		if byMessage["from-rotated"].Level != "W" || byMessage["from-rotated"].Count != 1 {
			t.Fatalf("rotated = %+v", byMessage["from-rotated"])
		}
		wantPanic := "panic: nil pointer\ngoroutine 1 [running]:\nmain.main()\n\t/src/main.go:10 +0x20"
		if panicGroup.Level != "E" || panicGroup.Plugin != "nats-executor" || panicGroup.Message != wantPanic {
			t.Fatalf("panic = %+v", panicGroup)
		}
		if panicGroup.FirstAt != now.Format(time.RFC3339) || panicGroup.LastAt != now.Format(time.RFC3339) {
			t.Fatalf("panic times = %+v", panicGroup)
		}
		if resp.Result.CoveredFrom != "2026-12-02T07:46:00Z" {
			t.Fatalf("covered_from = %s window %s", resp.Result.CoveredFrom, windowStart.Format(time.RFC3339))
		}
	})

	t.Run("panic only", func(t *testing.T) {
		dir := t.TempDir()
		writeProbeFile(t, dir, "NATS-Executor-cfg_stderr.log", "panic: boom\nstack line\n")
		resp, raw := callProbeLogNamed(t, dir, "NATS-Executor", []string{"cfg"}, 1, now)
		if !resp.Success || resp.Result == nil || len(resp.Result.Groups) != 1 {
			t.Fatalf("response %+v raw %s", resp, raw)
		}
		group := resp.Result.Groups[0]
		if group.Message != "panic: boom\nstack line" || group.Level != "E" || group.Plugin != "nats-executor" {
			t.Fatalf("group = %+v", group)
		}
		if group.FirstAt != now.Format(time.RFC3339) {
			t.Fatalf("times = %+v", group)
		}
		if resp.Result.CoveredFrom != now.Add(-time.Minute).Format(time.RFC3339) {
			t.Fatalf("covered_from = %s", resp.Result.CoveredFrom)
		}
	})

	t.Run("no file ignores other stdout", func(t *testing.T) {
		dir := t.TempDir()
		writeProbeFile(t, dir, "Telegraf-cfg_stdout.log", "time=2026-12-02T07:50:00Z level=ERROR msg=TELEGRAF_STDOUT_SECRET\n")
		writeProbeFile(t, dir, "NATS-Executor-cfg_stdout-old.log", "time=2026-12-02T07:50:00Z level=ERROR msg=rotated-only\n")
		resp, raw := callProbeLogNamed(t, dir, "NATS-Executor", []string{"cfg"}, 15, now)
		if resp.Success || resp.Code != probeLogCodeNoFile {
			t.Fatalf("response %+v raw %s", resp, raw)
		}
		if strings.Contains(string(raw), "TELEGRAF_STDOUT_SECRET") || strings.Contains(string(raw), "rotated-only") {
			t.Fatalf("no_file leaked content: %s", raw)
		}
	})

	t.Run("ready when stdout has no error", func(t *testing.T) {
		dir := t.TempDir()
		writeProbeFile(t, dir, "NATS-Executor-cfg_stdout.log", "time=2026-12-02T07:50:00Z level=INFO msg=INFO_ONLY_MARKER\n")
		resp, raw := callProbeLogNamed(t, dir, "NATS-Executor", []string{"cfg"}, 15, now)
		if !resp.Success || resp.Result == nil || len(resp.Result.Groups) != 0 {
			t.Fatalf("response %+v raw %s", resp, raw)
		}
		if strings.Contains(string(raw), "INFO_ONLY_MARKER") {
			t.Fatalf("info leaked: %s", raw)
		}
		if resp.Result.CoveredFrom != "2026-12-02T07:50:00Z" {
			t.Fatalf("covered_from = %s", resp.Result.CoveredFrom)
		}
	})
}

func TestReadProbeLogOTel(t *testing.T) {
	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	windowStart := now.Add(-15 * time.Minute)
	dir := t.TempDir()
	body := strings.Join([]string{
		"2026-12-02T07:50:00.934Z\tinfo\totelconftelemetry/tracer.go:47\tInternal trace telemetry disabled\t{\"password\":\"OTL_INFO_SECRET\"}",
		"2026-12-02T07:50:01.714Z\terror\tgraph/graph.go:437\tFailed to start component\t{\"error\":\"nats: no servers available\",\"id\":\"nats_jetstream\",\"token\":\"OTL_JSON_SECRET\"}",
		"2026-12-02T15:50:02.000+0800\twarn\tservice@v0.153.0/service.go:241\tReceiver is unstable\t{\"otelcol.component.id\":\"otlp\"}",
		"2026-12-02T06:00:00.000Z\terror\tgraph/graph.go:1\toutside window\t{\"id\":\"old\"}",
		"continuation without a timestamp",
	}, "\n")
	writeProbeFile(t, dir, "OTel-Collector-cfg_stderr.log", body+"\n")
	resp, raw := callProbeLogNamed(t, dir, "OTel-Collector", []string{"cfg"}, 15, now)
	if !resp.Success || resp.Result == nil || len(resp.Result.Groups) != 2 {
		t.Fatalf("response %+v raw %s", resp, raw)
	}
	if strings.Contains(string(raw), "OTL_INFO_SECRET") || strings.Contains(string(raw), "OTL_JSON_SECRET") || strings.Contains(string(raw), "outside window") {
		t.Fatalf("leaked or kept dropped line: %s", raw)
	}
	byMessage := map[string]probeLogGroup{}
	for _, group := range resp.Result.Groups {
		byMessage[group.Message] = group
	}
	failed := byMessage["Failed to start component: nats: no servers available"]
	if failed.Level != "E" || failed.Plugin != "nats_jetstream" || failed.Count != 1 {
		t.Fatalf("error = %+v", failed)
	}
	warn := byMessage["Receiver is unstable"]
	if warn.Level != "W" || warn.Plugin != "otlp" || warn.LastAt != "2026-12-02T07:50:02Z" {
		t.Fatalf("warn = %+v", warn)
	}
	if resp.Result.CoveredFrom != windowStart.Format(time.RFC3339) {
		t.Fatalf("covered_from = %s", resp.Result.CoveredFrom)
	}
}

func TestReadProbeLogSnmptrapd(t *testing.T) {
	now := time.Date(2026, 12, 2, 8, 0, 0, 0, time.UTC)
	dir := t.TempDir()
	body := strings.Join([]string{
		"Created directory: /var/lib/snmp/cert_indexes",
		"MIB search path: /usr/share/snmp/mibs",
		"Cannot find module (MTA-MIB): At line 1 in (none)",
		"NET-SNMP version 5.9.4.pre2",
		"Warning: host key verification is disabled",
		"couldn't open /tmp/snmp_trap.sock",
	}, "\n")
	writeProbeFile(t, dir, "Snmptrapd-cfg_stdout.log", body+"\n")
	writeProbeFile(t, dir, "Telegraf-cfg_stdout.log", "TELEGRAF_STDOUT_SECRET\n")
	resp, raw := callProbeLogNamed(t, dir, "Snmptrapd", []string{"cfg"}, 15, now)
	if !resp.Success || resp.Result == nil || len(resp.Result.Groups) != 4 {
		t.Fatalf("response %+v raw %s", resp, raw)
	}
	if strings.Contains(string(raw), "TELEGRAF_STDOUT_SECRET") || strings.Contains(string(raw), "NET-SNMP version") || strings.Contains(string(raw), "Created directory") {
		t.Fatalf("dropped line leaked: %s", raw)
	}
	levels := map[string]string{}
	for _, group := range resp.Result.Groups {
		levels[group.Message] = group.Level
		if group.Plugin != "snmptrapd" || group.FirstAt != now.Format(time.RFC3339) {
			t.Fatalf("group = %+v", group)
		}
	}
	if levels["MIB search path: /usr/share/snmp/mibs"] != "E" || levels["Cannot find module (MTA-MIB): At line 1 in (none)"] != "E" || levels["couldn't open /tmp/snmp_trap.sock"] != "E" {
		t.Fatalf("errors = %+v", levels)
	}
	if levels["Warning: host key verification is disabled"] != "W" {
		t.Fatalf("warning = %+v", levels)
	}
	if resp.Result.CoveredFrom != now.Add(-15*time.Minute).Format(time.RFC3339) {
		t.Fatalf("covered_from = %s", resp.Result.CoveredFrom)
	}
}

func beatsJSON(level, stamp, loggerName, service, message string) string {
	obj := map[string]string{
		"log.level":    level,
		"@timestamp":   stamp,
		"message":      message,
		"service.name": service,
	}
	if loggerName != "" {
		obj["log.logger"] = loggerName
	}
	if service == "" {
		delete(obj, "service.name")
	}
	encoded, err := json.Marshal(obj)
	if err != nil {
		panic(err)
	}
	return string(encoded)
}

func writeBeatsNDJSON(t *testing.T, dir, collector, name, body string) string {
	t.Helper()
	sub := filepath.Join(dir, strings.ToLower(collector))
	if err := os.MkdirAll(sub, 0o755); err != nil {
		t.Fatal(err)
	}
	full := filepath.Join(sub, name)
	if err := os.WriteFile(full, []byte(body), 0o644); err != nil {
		t.Fatal(err)
	}
	return full
}

func chtimes(t *testing.T, path string, when time.Time) {
	t.Helper()
	if err := os.Chtimes(path, when, when); err != nil {
		t.Fatal(err)
	}
}

func vectorLine(stamp, level, rest string) string {
	return stamp + " " + level + " " + rest
}

func ansibleLine(stamp, level, message string) string {
	return stamp + " " + level + " [ansible-executor] " + message
}
