import React, { useCallback, useEffect, useState } from "react";
import ContributePage from "./ContributePage.jsx";
import ContributorsPage from "./ContributorsPage.jsx";

const USER_TOKEN_KEY = "contrib_user_session_token";

const COMMUNITY_TABS = [
  ["contribute", "Contribute"],
  ["track", "Track Status"],
  ["contributors", "Contributors"],
  ["updates", "Research Updates"],
];

export default function CommunityPage({
  activeTab = "contribute",
  onChangeTab,
  initialCategory = "",
  initialFacilityId = "",
  initialParameter = "",
}) {
  const safeTab = COMMUNITY_TABS.some(([k]) => k === activeTab) ? activeTab : "contribute";

  const [authConfig, setAuthConfig] = useState({ google_enabled: false, google_client_id: null });
  const [authToken, setAuthToken] = useState(() => {
    try {
      return typeof window !== "undefined" ? window.localStorage.getItem(USER_TOKEN_KEY) || "" : "";
    } catch {
      return "";
    }
  });
  const [authUser, setAuthUser] = useState(null);

  useEffect(() => {
    fetch("/api/v1/contributions/auth/config")
      .then((r) => (r.ok ? r.json() : { google_enabled: false, google_client_id: null }))
      .then((d) => setAuthConfig(d))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!authToken) {
      setAuthUser(null);
      return;
    }
    fetch("/api/v1/contributions/auth/me", {
      headers: { Authorization: `Bearer ${authToken}` },
    })
      .then((r) => {
        if (!r.ok) throw new Error("expired");
        return r.json();
      })
      .then((d) => setAuthUser(d.user || null))
      .catch(() => {
        setAuthToken("");
        setAuthUser(null);
        try { window.localStorage.removeItem(USER_TOKEN_KEY); } catch { /* ignore */ }
      });
  }, [authToken]);

  const handleSignedIn = useCallback((token, user) => {
    setAuthToken(token || "");
    setAuthUser(user || null);
    try {
      if (token) window.localStorage.setItem(USER_TOKEN_KEY, token);
    } catch { /* ignore */ }
  }, []);

  const handleSignOut = useCallback(async () => {
    if (authToken) {
      await fetch("/api/v1/contributions/auth/logout", {
        method: "POST",
        headers: { Authorization: `Bearer ${authToken}` },
      }).catch(() => {});
    }
    setAuthToken("");
    setAuthUser(null);
    try { window.localStorage.removeItem(USER_TOKEN_KEY); } catch { /* ignore */ }
  }, [authToken]);

  return (
    <div style={{ width: "100%", maxWidth: 960, margin: "0 auto", display: "flex", flexDirection: "column", gap: 20 }}>
      {/* Shared Community Heading & Persistent 4-Tab Bar */}
      <div style={{ textAlign: "center", padding: "18px 12px 2px" }}>
        <div className="apple-feature-kicker">Community</div>
        <h2
          style={{
            margin: "0 0 10px",
            fontSize: "clamp(1.85rem, 3.8vw, 2.55rem)",
            fontWeight: 700,
            letterSpacing: "-0.03em",
            color: "var(--text)",
          }}
        >
          Research is better together.
        </h2>
        <p className="muted-meta" style={{ maxWidth: 640, margin: "0 auto", fontSize: "1rem" }}>
          Help improve the accuracy, transparency and usefulness of India&apos;s data center research.
        </p>

        {/* Persistent Navigation Bar — Always Visible in the Exact Same Position */}
        <nav
          className="subnav-pills"
          aria-label="Community navigation"
          style={{ marginTop: 18, marginBottom: 0, justifyContent: "center" }}
        >
          {COMMUNITY_TABS.map(([key, label]) => (
            <button
              key={key}
              type="button"
              role="tab"
              aria-selected={safeTab === key}
              className={safeTab === key ? "btn" : "btn-secondary"}
              onClick={() => onChangeTab?.(key)}
            >
              {label}
            </button>
          ))}
        </nav>
      </div>

      {/* Keep panels mounted so switching tabs is instant with zero layout shift or loading flash */}
      <div style={{ width: "100%", minHeight: 340 }}>
        <div
          className={safeTab === "contribute" || safeTab === "track" ? "community-panel-fade" : ""}
          style={{ display: safeTab === "contribute" || safeTab === "track" ? "block" : "none", width: "100%" }}
        >
          <ContributePage
            embedded
            embeddedTab={safeTab === "track" ? "track" : "contribute"}
            onTabChange={(t) => onChangeTab?.(t)}
            initialCategory={initialCategory}
            initialFacilityId={initialFacilityId}
            initialParameter={initialParameter}
            onNavigate={(dest) => onChangeTab?.(dest)}
            authConfig={authConfig}
            authToken={authToken}
            authUser={authUser}
            onSignedIn={handleSignedIn}
            onSignOut={handleSignOut}
          />
        </div>

        <div
          className={safeTab === "contributors" || safeTab === "updates" ? "community-panel-fade" : ""}
          style={{ display: safeTab === "contributors" || safeTab === "updates" ? "block" : "none", width: "100%" }}
        >
          <ContributorsPage
            embedded
            mode={safeTab === "updates" ? "updates" : "contributors"}
            onNavigate={(dest) => onChangeTab?.(dest)}
          />
        </div>
      </div>
    </div>
  );
}
