package authority

import (
	"strings"
	"testing"
)

func TestIdentityKeyIsTenantAndPurposeSeparated(t *testing.T) {
	const secret = "test-rum-identity-hmac-secret-at-least-32-bytes"
	if got := DeriveIdentityKey(secret, "user", "tenant-a", "user-42"); got == "" {
		t.Fatal("identity key must be non-empty")
	}
	if DeriveIdentityKey(secret, "user", "tenant-a", "same-id") == DeriveIdentityKey(secret, "session", "tenant-a", "same-id") {
		t.Fatal("user and session domains must differ")
	}
	if DeriveIdentityKey(secret, "user", "tenant-a", "user-42") == DeriveIdentityKey(secret, "user", "tenant-b", "user-42") {
		t.Fatal("tenant authority must affect the key")
	}
	if DeriveIdentityKey(secret, "user", "tenant-a", "user-42") != DeriveIdentityKey(secret, "user", "tenant-a", "user-42") {
		t.Fatal("identity key must be deterministic")
	}
}

func TestIdentityKeyRejectsIncompleteInput(t *testing.T) {
	if DeriveIdentityKey("", "user", "tenant-a", "user-42") != "" {
		t.Fatal("missing secret must yield empty key")
	}
	if DeriveIdentityKey("secret", "unknown", "tenant-a", "user-42") != "" {
		t.Fatal("unknown purpose must yield empty key")
	}
	if DeriveIdentityKey("secret", "user", "", "user-42") != "" {
		t.Fatal("missing tenant must yield empty key")
	}
}

func TestAnonymousUserIdentityIsSessionScoped(t *testing.T) {
	if UserIdentityMaterial("", "session-1") == UserIdentityMaterial("", "session-2") {
		t.Fatal("anonymous identity must remain session scoped")
	}
	if got := UserIdentityMaterial("user-42", "session-1"); got != "user-42" {
		t.Fatalf("explicit user identity changed: %q", got)
	}
	if got := UserIdentityMaterial("", ""); got != "" {
		t.Fatalf("missing identities must remain empty: %q", got)
	}
}

func TestLoginIdentityMaterialAllowsEmailAndDropsSecrets(t *testing.T) {
	if got := LoginIdentityMaterial("  admin@example.com  "); got != "admin@example.com" {
		t.Fatalf("email login = %q", got)
	}
	if got := LoginIdentityMaterial("user-42"); got != "user-42" {
		t.Fatalf("plain login = %q", got)
	}
	long := strings.Repeat("a", 130)
	if got := LoginIdentityMaterial(long); got != strings.Repeat("a", 128) {
		t.Fatalf("truncated login length = %d", len(got))
	}
	jwt := "eyJhbGciOiJIUzI1NiJ9.payload.signature"
	if got := LoginIdentityMaterial(jwt); got != "" {
		t.Fatalf("jwt login = %q", got)
	}
	if got := LoginIdentityMaterial("password=hunter2"); got != "" {
		t.Fatalf("secret login = %q", got)
	}
	if got := LoginIdentityMaterial("   "); got != "" {
		t.Fatalf("blank login = %q", got)
	}
}
