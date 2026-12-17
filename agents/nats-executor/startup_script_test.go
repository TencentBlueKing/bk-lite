package main

import (
	"bytes"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func setupStartupHarness(t *testing.T) (binDir string, markerFile string, caFile string) {
	t.Helper()

	dir := t.TempDir()
	binDir = filepath.Join(dir, "bin")
	if err := os.MkdirAll(binDir, 0o755); err != nil {
		t.Fatalf("mkdir bin: %v", err)
	}
	markerFile = filepath.Join(dir, "supervisord-called")
	fakeSupervisor := filepath.Join(binDir, "supervisord")
	script := "#!/bin/bash\nprintf '%s\\n' \"$*\" > \"" + markerFile + "\"\n"
	if err := os.WriteFile(fakeSupervisor, []byte(script), 0o755); err != nil {
		t.Fatalf("write fake supervisord: %v", err)
	}

	caFile = filepath.Join(dir, "ca.crt")
	if err := os.WriteFile(caFile, []byte("FAKE-CA"), 0o644); err != nil {
		t.Fatalf("write ca file: %v", err)
	}
	return binDir, markerFile, caFile
}

func runStartupScript(t *testing.T, binDir string, envMap map[string]string) (string, error) {
	t.Helper()

	cmd := exec.Command("bash", filepath.Join("support-files", "startup.sh"))
	env := []string{"PATH=" + binDir + ":" + os.Getenv("PATH")}
	for k, v := range envMap {
		env = append(env, k+"="+v)
	}
	cmd.Env = env

	var out bytes.Buffer
	cmd.Stdout = &out
	cmd.Stderr = &out
	err := cmd.Run()
	return out.String(), err
}

func TestStartupScriptRejectsMissingOrInvalidConfigWithoutLeakingSecrets(t *testing.T) {
	binDir, markerFile, _ := setupStartupHarness(t)
	sentinelSecret := "SENTINEL_7294_DO_NOT_LEAK"

	cases := []struct {
		name string
		env  map[string]string
	}{
		{
			name: "missing NATS_URLS",
			env:  map[string]string{"NATS_INSTANCE_ID": "exec-1"},
		},
		{
			name: "whitespace NATS_URLS",
			env:  map[string]string{"NATS_URLS": "   ", "NATS_INSTANCE_ID": "exec-1"},
		},
		{
			name: "placeholder NATS_URLS",
			env:  map[string]string{"NATS_URLS": "${NATS_URLS}", "NATS_INSTANCE_ID": "exec-1"},
		},
		{
			name: "missing NATS_INSTANCE_ID",
			env:  map[string]string{"NATS_URLS": "nats://u:" + sentinelSecret + "@nats:4222"},
		},
		{
			name: "tls missing NATS_CA_FILE",
			env:  map[string]string{"NATS_URLS": "tls://u:" + sentinelSecret + "@nats:4222", "NATS_INSTANCE_ID": "exec-1"},
		},
		{
			name: "tls unreadable NATS_CA_FILE",
			env: map[string]string{
				"NATS_URLS":        "tls://u:" + sentinelSecret + "@nats:4222",
				"NATS_INSTANCE_ID": "exec-1",
				"NATS_CA_FILE":     filepath.Join(t.TempDir(), "missing-ca.crt"),
			},
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			cfgPath := filepath.Join(t.TempDir(), "config.yml")
			tc.env["NATS_EXECUTOR_CONFIG_FILE"] = cfgPath

			output, err := runStartupScript(t, binDir, tc.env)
			if err == nil {
				t.Fatalf("expected error, got nil; output=%s", output)
			}
			if strings.Contains(output, sentinelSecret) {
				t.Fatalf("startup output leaked credential sentinel: %s", output)
			}
			if _, statErr := os.Stat(cfgPath); !os.IsNotExist(statErr) {
				t.Fatalf("config file should not be created on failure: %v", statErr)
			}
			if _, statErr := os.Stat(markerFile); !os.IsNotExist(statErr) {
				t.Fatalf("supervisord should not be started on failure")
			}
		})
	}
}

func TestStartupScriptGenerates0600ConfigAndUpgradesExisting0644File(t *testing.T) {
	binDir, markerFile, caFile := setupStartupHarness(t)

	t.Run("fresh non-tls render with 0600 permissions", func(t *testing.T) {
		cfgPath := filepath.Join(t.TempDir(), "config.yml")
		wantURL := "nats://executor:synth-secret-1@nats:4222"
		output, err := runStartupScript(t, binDir, map[string]string{
			"NATS_URLS":                 wantURL,
			"NATS_INSTANCE_ID":          "exec-fresh",
			"NATS_EXECUTOR_CONFIG_FILE": cfgPath,
		})
		if err != nil {
			t.Fatalf("startup failed: %v, output=%s", err, output)
		}

		info, err := os.Stat(cfgPath)
		if err != nil {
			t.Fatalf("stat config: %v", err)
		}
		if got := info.Mode().Perm(); got != 0o600 {
			t.Fatalf("expected config perm 0600, got %04o", got)
		}
		cfg, err := loadConfig(cfgPath)
		if err != nil {
			t.Fatalf("loadConfig failed: %v", err)
		}
		if cfg.NATSUrls != wantURL || cfg.NATSInstanceID != "exec-fresh" || cfg.TLSEnabled != "" {
			t.Fatalf("unexpected parsed config: %+v", cfg)
		}
		marker, err := os.ReadFile(markerFile)
		if err != nil || strings.TrimSpace(string(marker)) != "-n" {
			t.Fatalf("expected supervisord -n to run, err=%v marker=%q", err, string(marker))
		}
	})

	t.Run("upgrades pre-existing 0644 config file to 0600", func(t *testing.T) {
		cfgPath := filepath.Join(t.TempDir(), "config.yml")
		if err := os.WriteFile(cfgPath, []byte("nats_urls: \"nats://old:old@nats:4222\"\n"), 0o644); err != nil {
			t.Fatalf("seed old config: %v", err)
		}
		if err := os.Chmod(cfgPath, 0o644); err != nil {
			t.Fatalf("chmod old config: %v", err)
		}

		wantURL := "tls://executor:rotated-secret-2@nats:4222"
		output, err := runStartupScript(t, binDir, map[string]string{
			"NATS_URLS":                 wantURL,
			"NATS_INSTANCE_ID":          "exec-tls",
			"NATS_CA_FILE":              caFile,
			"NATS_EXECUTOR_CONFIG_FILE": cfgPath,
		})
		if err != nil {
			t.Fatalf("startup failed: %v, output=%s", err, output)
		}

		info, err := os.Stat(cfgPath)
		if err != nil {
			t.Fatalf("stat upgraded config: %v", err)
		}
		if got := info.Mode().Perm(); got != 0o600 {
			t.Fatalf("expected upgraded config perm 0600, got %04o", got)
		}
		cfg, err := loadConfig(cfgPath)
		if err != nil {
			t.Fatalf("loadConfig failed: %v", err)
		}
		if cfg.NATSUrls != wantURL || cfg.NATSInstanceID != "exec-tls" || cfg.TLSEnabled != "true" || cfg.TLSCAFile != caFile {
			t.Fatalf("unexpected upgraded TLS config: %+v", cfg)
		}
	})

	t.Run("rejects symlink config path", func(t *testing.T) {
		dir := t.TempDir()
		target := filepath.Join(dir, "real.yml")
		if err := os.WriteFile(target, []byte("keep"), 0o644); err != nil {
			t.Fatalf("write target: %v", err)
		}
		link := filepath.Join(dir, "config.yml")
		if err := os.Symlink(target, link); err != nil {
			t.Fatalf("symlink: %v", err)
		}
		output, err := runStartupScript(t, binDir, map[string]string{
			"NATS_URLS":                 "nats://executor:synth@nats:4222",
			"NATS_INSTANCE_ID":          "exec-symlink",
			"NATS_EXECUTOR_CONFIG_FILE": link,
		})
		if err == nil || !strings.Contains(output, "symlink") {
			t.Fatalf("expected symlink rejection, err=%v output=%s", err, output)
		}
	})
}

func TestDockerfileRemovesBuiltInCredentialsAndSetsExplicitPerms(t *testing.T) {
	data, err := os.ReadFile(filepath.Join("support-files", "Dockerfile"))
	if err != nil {
		t.Fatalf("read Dockerfile: %v", err)
	}
	text := string(data)
	if strings.Contains(text, "admin:password") {
		t.Fatal("Dockerfile must not contain built-in NATS credentials")
	}
	if !strings.Contains(text, `ENV NATS_URLS ""`) {
		t.Fatal("Dockerfile must default NATS_URLS to empty string")
	}
	if !strings.Contains(text, "chmod 0755 /opt /opt/startup.sh /opt/nats-executor") {
		t.Fatal("Dockerfile must set explicit 0755 permissions on executor files")
	}
	if !strings.Contains(text, "chmod 0644 /etc/supervisor/conf.d/service.conf") {
		t.Fatal("Dockerfile must set explicit 0644 permissions on service.conf")
	}
}
