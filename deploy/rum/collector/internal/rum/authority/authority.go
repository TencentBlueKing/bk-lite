package authority

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"regexp"
	"strings"
	"unicode/utf8"
)

// Login material may contain '@'. safeStableID stays strict for session IDs.
// Values that match the collector's existing secret or JWT rules are dropped.
var (
	loginSecretPattern = regexp.MustCompile(`(?i)(authorization|cookie|password|token|secret)\s*[:=]\s*[^\s,;]+`)
	loginJWTPattern    = regexp.MustCompile(`\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b`)
)

const loginIdentityLimit = 128

// LoginIdentityMaterial is the setUser account used for rum.user.login and the
// user HMAC. Empty, secret, and JWT values are not identities.
func LoginIdentityMaterial(raw string) string {
	value := strings.TrimSpace(raw)
	if value == "" || loginSecretPattern.MatchString(value) || loginJWTPattern.MatchString(value) {
		return ""
	}
	if utf8.RuneCountInString(value) <= loginIdentityLimit {
		return value
	}
	count := 0
	for index := range value {
		if count == loginIdentityLimit {
			return value[:index]
		}
		count++
	}
	return value
}

const erasureIdentityDomain = "core-rum-identity-v1"
const anonymousSessionIdentityDomain = "anonymous-session"

// DeriveIdentityKey returns a stable pseudonymous hash for a replay identity
// (user or session). The raw value never leaves the receiver; object keys and
// sessionization only see this hash. The same digest is the active erasure
// fence identity, so queued telemetry can be rejected without retaining the
// original user or session identifier.
func DeriveIdentityKey(secret, kind, tenantID, rawID string) string {
	if secret == "" || tenantID == "" || rawID == "" || (kind != "user" && kind != "session") {
		return ""
	}
	mac := hmac.New(sha256.New, []byte(secret))
	_, _ = mac.Write([]byte(strings.Join([]string{
		erasureIdentityDomain,
		kind,
		tenantID,
		rawID,
	}, "\x00")))
	return hex.EncodeToString(mac.Sum(nil))
}

// UserIdentityMaterial gives anonymous traffic a stable, erasable user fence
// without inventing or retaining a raw user identity.
func UserIdentityMaterial(rawUserID, rawSessionID string) string {
	if rawUserID != "" {
		return rawUserID
	}
	if rawSessionID == "" {
		return ""
	}
	return anonymousSessionIdentityDomain + "\x00" + rawSessionID
}
