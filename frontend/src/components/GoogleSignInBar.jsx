import React, { useEffect, useRef, useState } from "react";

export default function GoogleSignInBar({
  authConfig,
  authUser,
  onSignedIn,
  onSignOut,
  compact = false,
}) {
  const btnRef = useRef(null);
  const [authErr, setAuthErr] = useState("");
  const [busy, setBusy] = useState(false);

  const clientId = authConfig?.google_client_id || "";
  const googleEnabled = Boolean(authConfig?.google_enabled && clientId);

  useEffect(() => {
    if (authUser || !googleEnabled || !btnRef.current) return undefined;
    let cancelled = false;
    let attempts = 0;

    const initGsi = () => {
      if (cancelled || !btnRef.current) return;
      const g = window.google?.accounts?.id;
      if (!g) {
        if (attempts < 25) {
          attempts += 1;
          window.setTimeout(initGsi, 200);
        }
        return;
      }
      g.initialize({
        client_id: clientId,
        callback: async (response) => {
          if (!response?.credential) return;
          setAuthErr("");
          setBusy(true);
          try {
            const r = await fetch("/api/v1/contributions/auth/google", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ credential: response.credential }),
            });
            const data = await r.json().catch(() => ({}));
            if (!r.ok) {
              setAuthErr(data.detail || "Could not sign in with Google.");
              return;
            }
            onSignedIn?.(data.token, data.user);
          } catch {
            setAuthErr("Network error while signing in with Google.");
          } finally {
            setBusy(false);
          }
        },
      });
      btnRef.current.innerHTML = "";
      g.renderButton(btnRef.current, {
        theme: document.documentElement.getAttribute("data-theme") === "dark" ? "filled_black" : "outline",
        size: compact ? "medium" : "large",
        shape: "pill",
        text: "continue_with",
        width: compact ? 220 : 260,
      });
    };

    initGsi();
    return () => {
      cancelled = true;
      if (btnRef.current) btnRef.current.innerHTML = "";
    };
  }, [authUser, googleEnabled, clientId, compact, onSignedIn]);

  if (authUser) {
    const initial = (authUser.display_name || authUser.email || "U").trim().charAt(0).toUpperCase();
    return (
      <div
        key="google-signed-in"
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: 10,
        }}
      >
        {authUser.picture_url ? (
          <img
            src={authUser.picture_url}
            alt={authUser.display_name || "Profile"}
            title={authUser.display_name || authUser.email}
            referrerPolicy="no-referrer"
            style={{ width: 34, height: 34, borderRadius: "50%", flexShrink: 0, objectFit: "cover", border: "1px solid var(--border-subtle)" }}
          />
        ) : (
          <div
            title={authUser.display_name || authUser.email}
            aria-label={authUser.display_name || "Profile"}
            style={{
              width: 34,
              height: 34,
              borderRadius: "50%",
              flexShrink: 0,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              background: "var(--accent-soft)",
              color: "var(--accent)",
              fontWeight: 600,
              fontSize: "0.9rem",
            }}
          >
            {initial}
          </div>
        )}
        <button type="button" className="btn-secondary" style={{ fontSize: "0.82rem", padding: "6px 14px" }} onClick={onSignOut}>
          Sign out
        </button>
      </div>
    );
  }

  if (!googleEnabled) {
    return (
      <div
        key="google-setup-pending"
        className="subcard"
        style={{
          fontSize: "0.82rem",
          color: "var(--text-secondary)",
          padding: compact ? "10px 12px" : "12px 14px",
        }}
      >
        <strong style={{ color: "var(--text)" }}>Google Sign-In setup pending.</strong>{" "}
        Add <code>GOOGLE_CLIENT_ID</code> to the backend <code>.env</code> file and restart the server to enable one-click Google tracking. You can still submit and track using your reference number and token.
      </div>
    );
  }

  return (
    <div key="google-signed-out" style={{ display: "flex", flexDirection: "column", gap: 8, alignItems: compact ? "flex-start" : "center" }}>
      <div ref={btnRef} style={{ minHeight: 40, opacity: busy ? 0.6 : 1 }} />
      {busy && <span className="muted-footnote" style={{ margin: 0 }}>Signing in...</span>}
      {authErr && <div className="banner-err" style={{ margin: 0, width: "100%" }}>{authErr}</div>}
    </div>
  );
}
