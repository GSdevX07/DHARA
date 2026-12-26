import React, { useEffect, useState } from "react";

const FEMALE_HINTS = ["female", "samantha", "victoria", "karen", "zira", "aria", "jenny", "google uk english female", "heera", "veena"];
const MALE_HINTS = ["male", "alex", "daniel", "david", "mark", "guy", "google uk english male", "ravi", "rishi"];

export default function VoiceChatbot({ health }) {
  const [messages, setMessages] = useState([
    {
      role: "bot",
      text: "Scope Notice: This chatbot queries the legacy v4 SQLite baseline (29 entity records, 24 unique entities, 110 provenance rows, 5 US community concerns) plus matched environmental stations. It does NOT query all 508 Phase 13B tracked entities or 75 corporate operators — use Tab 7 (Research Explorer) for the complete corpus. Undisclosed figures are reported as UNAVAILABLE.",
    },
  ]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);

  // Task 5: Explicit user choice BEFORE spoken interaction begins (NO silent preselection)
  const [voiceMode, setVoiceMode] = useState(null); // null | "male" | "female" | "text_only"
  const [availableVoices, setAvailableVoices] = useState([]);
  const [listening, setListening] = useState(false);
  const [voiceNotice, setVoiceNotice] = useState("");
  const [selectedVoiceInfo, setSelectedVoiceInfo] = useState("");

  const hasSpeechSynthesis = typeof window !== "undefined" && "speechSynthesis" in window;
  const SpeechRec =
    typeof window !== "undefined" && (window.SpeechRecognition || window.webkitSpeechRecognition);

  const isLiveGemini = health?.chatbot_mode === "live_gemini_api";

  useEffect(() => {
    if (!hasSpeechSynthesis) {
      setVoiceNotice("Browser Text-to-Speech (SpeechSynthesis) is unavailable in this environment; Text Only fallback applies.");
      return;
    }
    const loadVoices = () => {
      const voices = window.speechSynthesis.getVoices() || [];
      setAvailableVoices(voices);
    };
    loadVoices();
    window.speechSynthesis.onvoiceschanged = loadVoices;
  }, [hasSpeechSynthesis]);

  const pickVoiceHonest = (gender) => {
    if (!availableVoices.length) {
      return {
        voice: null,
        matchedExplicitly: false,
        note: "Browser exposes no named SpeechSynthesis voices; falling back to default system voice (voice gender cannot be guaranteed).",
      };
    }
    const hints = gender === "female" ? FEMALE_HINTS : MALE_HINTS;
    const enVoices = availableVoices.filter((v) => (v.lang || "").toLowerCase().startsWith("en"));
    const pool = enVoices.length ? enVoices : availableVoices;
    const match = pool.find((v) => hints.some((h) => v.name.toLowerCase().includes(h)));
    if (match) {
      return {
        voice: match,
        matchedExplicitly: true,
        note: `Best-effort voice match: "${match.name}" (${match.lang}). Note: browser voice APIs do not expose verified gender metadata, so gender is heuristic only.`,
      };
    }
    return {
      voice: pool[0] || availableVoices[0],
      matchedExplicitly: false,
      note: `No ${gender}-labeled voice found in this browser; falling back to "${(pool[0] || availableVoices[0]).name}". Voice gender cannot be guaranteed.`,
    };
  };

  const handleChooseVoiceMode = (choice) => {
    setVoiceMode(choice);
    if (choice === "text_only") {
      if (hasSpeechSynthesis) window.speechSynthesis.cancel();
      setSelectedVoiceInfo("Text Only mode active. Spoken audio output is disabled.");
      setVoiceNotice("");
      return;
    }
    if (!hasSpeechSynthesis) {
      setSelectedVoiceInfo("SpeechSynthesis unavailable in this browser; running in Text Only fallback.");
      return;
    }
    const res = pickVoiceHonest(choice);
    setSelectedVoiceInfo(res.note);
  };

  const speakText = (text) => {
    if (!voiceMode || voiceMode === "text_only" || !hasSpeechSynthesis) return;
    try {
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(text);
      const res = pickVoiceHonest(voiceMode);
      if (res.voice) utter.voice = res.voice;
      setSelectedVoiceInfo(res.note);
      window.speechSynthesis.speak(utter);
    } catch {
      setVoiceNotice("Voice playback failed in this browser; continuing cleanly in text mode.");
    }
  };

  const startVoiceInput = () => {
    if (!voiceMode) {
      setVoiceNotice("Please select Male Voice, Female Voice, or Text Only before starting spoken interaction.");
      return;
    }
    if (!SpeechRec) {
      setVoiceNotice("Browser Speech Recognition (microphone STT) is not supported in this browser; please type your question below.");
      return;
    }
    try {
      const rec = new SpeechRec();
      rec.lang = "en-US";
      rec.interimResults = false;
      rec.onstart = () => setListening(true);
      rec.onend = () => setListening(false);
      rec.onerror = () => {
        setListening(false);
        setVoiceNotice("Microphone recognition could not start (permission denied or unsupported); continuing cleanly in text mode.");
      };
      rec.onresult = (evt) => {
        const transcript = evt.results?.[0]?.[0]?.transcript || "";
        if (transcript) setInput(transcript);
      };
      rec.start();
    } catch {
      setListening(false);
      setVoiceNotice("Microphone recognition unavailable; continuing cleanly in text mode.");
    }
  };

  const sendMessage = async (overrideQuery) => {
    const q = (overrideQuery !== undefined ? overrideQuery : input).trim();
    if (!q) return;
    setMessages((m) => [...m, { role: "user", text: q }]);
    if (overrideQuery === undefined) setInput("");
    setLoading(true);
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: q }),
      });
      const data = await res.json();
      const reply = data.answer || "No grounded answer returned.";
      const modeBadge = data.mode === "live_gemini_api" ? "Live Gemini API Mode" : "Deterministic SQLite Fallback Mode";
      setMessages((m) => [...m, { role: "bot", text: `${reply}\n\n[Backend Mode: ${modeBadge}]` }]);
      speakText(reply);
    } catch (e) {
      setMessages((m) => [...m, { role: "bot", text: `Error querying backend: ${e.message}` }]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="card">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8, marginBottom: 10 }}>
        <h3 style={{ margin: 0 }}>Grounded Sustainability Assistant (Voice + Provenance)</h3>
        <span className={`badge ${isLiveGemini ? "badge-ok" : "badge-warn"}`} style={{ fontSize: "0.84rem", padding: "4px 10px" }}>
          {isLiveGemini ? "Live Gemini API Mode (Backend .env)" : "Deterministic SQLite Fallback Mode (No GEMINI_API_KEY)"}
        </span>
      </div>

      {/* Task 5: Explicit Voice Mode Selection Prompt before spoken interaction begins */}
      <div style={{ background: "#f0f9ff", border: "1px solid #7dd3fc", borderRadius: 6, padding: 12, marginBottom: 12 }}>
        <strong style={{ display: "block", marginBottom: 6 }}>
          {voiceMode === null
            ? "Choose Your Interaction Mode Before Spoken Interaction Begins:"
            : `Selected Mode: ${voiceMode === "male" ? "Male Voice" : voiceMode === "female" ? "Female Voice" : "Text Only"}`}
        </strong>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
          <button className={voiceMode === "male" ? "btn" : "btn-secondary"} onClick={() => handleChooseVoiceMode("male")}>
            Male Voice
          </button>
          <button className={voiceMode === "female" ? "btn" : "btn-secondary"} onClick={() => handleChooseVoiceMode("female")}>
            Female Voice
          </button>
          <button className={voiceMode === "text_only" ? "btn" : "btn-secondary"} onClick={() => handleChooseVoiceMode("text_only")}>
            Text Only
          </button>
          <button className="btn-secondary" onClick={startVoiceInput} disabled={listening || !voiceMode || voiceMode === "text_only"}>
            {listening ? "Listening..." : "Speak Question (Mic)"}
          </button>
          {hasSpeechSynthesis && voiceMode && voiceMode !== "text_only" && (
            <button className="btn-secondary" onClick={() => window.speechSynthesis.cancel()}>
              Stop Audio
            </button>
          )}
        </div>
        {selectedVoiceInfo && (
          <p style={{ fontSize: "0.82rem", color: "#334155", margin: "8px 0 0 0" }}>{selectedVoiceInfo}</p>
        )}
      </div>

      {voiceNotice && <div className="banner-warn">{voiceNotice}</div>}

      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 10 }}>
        <span style={{ fontSize: "0.82rem", color: "#475569", alignSelf: "center" }}>Quick verified tests:</span>
        <button className="btn-secondary" style={{ fontSize: "0.78rem", padding: "3px 8px" }} onClick={() => sendMessage("What is Google Council Bluffs CY 2025 water consumption?")}>
          Council Bluffs Water (Factual)
        </button>
        <button className="btn-secondary" style={{ fontSize: "0.78rem", padding: "3px 8px" }} onClick={() => sendMessage("What is Google Singapore Q2 2026 TTM PUE?")}>
          Singapore PUE (Factual)
        </button>
        <button className="btn-secondary" style={{ fontSize: "0.78rem", padding: "3px 8px" }} onClick={() => sendMessage("What is the exact GPU chip count of CtrlS Mumbai DC1?")}>
          CtrlS Chip Count (Missing Data Test)
        </button>
      </div>

      <div className="chat-box">
        {messages.map((m, idx) => (
          <div key={idx} className={`msg ${m.role}`} style={{ whiteSpace: "pre-line" }}>
            <strong>{m.role === "user" ? "You" : "Assistant"}:</strong> {m.text}
          </div>
        ))}
      </div>

      <div style={{ display: "flex", gap: 10 }}>
        <input
          className="input"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && sendMessage()}
          placeholder="Ask about Council Bluffs water, Singapore PUE, CtrlS Mumbai, or live environmental matches..."
        />
        <button className="btn" onClick={() => sendMessage()} disabled={loading}>
          {loading ? "Querying..." : "Send"}
        </button>
      </div>
    </div>
  );
}
