"use client";

import { useRef, useState } from "react";
import { VOICE_WS } from "@/lib/api";

export default function CallPage() {
  const [log, setLog] = useState("Idle. Click Start call, allow microphone, then speak after the agent greets you.\n");
  const [status, setStatus] = useState("idle");
  const wsRef = useRef<WebSocket | null>(null);
  const recRef = useRef<SpeechRecognition | null>(null);

  function append(line: string) {
    setLog((prev) => prev + line + "\n");
  }

  function playWav(b64: string) {
    if (!b64) return;
    const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    const blob = new Blob([bytes], { type: "audio/wav" });
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    audio.play().catch(() => append("[audio playback blocked — check browser autoplay]"));
  }

  function startRecognition() {
    const SR = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SR) {
      append("Browser SpeechRecognition not available. Type in the box instead, or use Chrome.");
      return;
    }
    const rec: SpeechRecognition = new SR();
    rec.continuous = true;
    rec.interimResults = false;
    rec.lang = "en-IN";
    rec.onresult = (ev: SpeechRecognitionEvent) => {
      const text = Array.from(ev.results).slice(-1)[0][0].transcript;
      append("Citizen: " + text);
      wsRef.current?.send(JSON.stringify({ type: "transcript", text }));
    };
    rec.onerror = () => append("[speech recognition error — you can type instead]");
    rec.start();
    recRef.current = rec;
  }

  function start() {
    const ws = new WebSocket(VOICE_WS);
    wsRef.current = ws;
    setStatus("connecting");
    ws.onopen = () => {
      setStatus("live");
      append("Connected to voice agent.");
      startRecognition();
    };
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.type === "agent_turn") {
        append("Agent [" + (msg.node || "") + "]: " + msg.text);
        playWav(msg.audio_b64);
      }
      if (msg.type === "session_end") {
        append("Call ended. Case: " + JSON.stringify(msg.case || {}));
        setStatus("ended");
        recRef.current?.stop();
      }
    };
    ws.onclose = () => setStatus("closed");
  }

  function sendTyped(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const input = e.currentTarget.elements.namedItem("typed") as HTMLInputElement;
    const text = input.value.trim();
    if (!text || !wsRef.current) return;
    append("Citizen: " + text);
    wsRef.current.send(JSON.stringify({ type: "transcript", text }));
    input.value = "";
  }

  return (
    <main className="wrap">
      <h1>Citizen call console</h1>
      <p className="muted">
        Test SIP/LiveKit is not configured on this host. This console is a real two-way session:
        browser speech recognition (or typed speech) → grievance agent → Windows SAPI TTS playback.
        Not the official 1930 line.
      </p>
      <div className="row">
        <button className="btn" onClick={start} disabled={status === "live"}>Start call</button>
        <button className="btn secondary" onClick={() => wsRef.current?.send(JSON.stringify({ type: "end" }))}>End</button>
        <span className="muted">{status}</span>
      </div>
      <div className="log">{log}</div>
      <form className="row" onSubmit={sendTyped}>
        <input name="typed" placeholder="Type what the citizen says (works without mic STT)" style={{ flex: 1 }} />
        <button className="btn" type="submit">Send utterance</button>
      </form>
    </main>
  );
}
