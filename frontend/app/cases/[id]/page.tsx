"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { api, token } from "@/lib/api";

export default function CasePage() {
  const params = useParams<{ id: string }>();
  const [data, setData] = useState<any>(null);
  const [status, setStatus] = useState("");
  const [priority, setPriority] = useState("");

  async function load() {
    const row = await api(`/api/cases/${params.id}`);
    setData(row);
    setStatus(row.status);
    setPriority(row.priority);
  }

  useEffect(() => {
    if (!token()) window.location.href = "/login";
    else load();
  }, [params.id]);

  async function save() {
    await api(`/api/cases/${params.id}`, {
      method: "PATCH",
      body: JSON.stringify({ status, priority }),
    });
    await load();
  }

  if (!data) return <main className="wrap">Loading…</main>;

  return (
    <main className="wrap">
      <a href="/dashboard">← Queue</a>
      <h1>{data.case_number}</h1>
      <p className={`prio-${data.priority}`}>{data.priority} · {data.fraud_type} · {data.status}</p>
      <p>{data.ai_summary}</p>
      <p className="muted">{data.priority_reason} Confidence {data.priority_confidence}</p>
      <div className="card">
        <div className="row">
          <label>Status
            <select value={status} onChange={(e) => setStatus(e.target.value)}>
              {["PENDING_REVIEW", "ASSIGNED", "IN_PROGRESS", "COMPLETED", "REJECTED"].map((s) => <option key={s}>{s}</option>)}
            </select>
          </label>
          <label>Priority
            <select value={priority} onChange={(e) => setPriority(e.target.value)}>
              {["CRITICAL", "HIGH", "MEDIUM", "LOW"].map((s) => <option key={s}>{s}</option>)}
            </select>
          </label>
          <button className="btn" onClick={save}>Save + audit</button>
        </div>
      </div>
      <h2>Victim</h2>
      <pre>{JSON.stringify(data.victim, null, 2)}</pre>
      <h2>Incident</h2>
      <pre>{JSON.stringify(data.incident, null, 2)}</pre>
      <h2>Transactions</h2>
      <pre>{JSON.stringify(data.transactions, null, 2)}</pre>
      <h2>Suspects</h2>
      <pre>{JSON.stringify(data.suspects, null, 2)}</pre>
      <h2>Transcript</h2>
      <div className="log">{data.transcripts?.map((t: any) => `${t.speaker}: ${t.original_text}`).join("\n")}</div>
      <h2>Calls</h2>
      <pre>{JSON.stringify(data.calls, null, 2)}</pre>
      <h2>Evidence</h2>
      <pre>{JSON.stringify(data.evidence, null, 2)}</pre>
      <h2>AI decisions</h2>
      <pre>{JSON.stringify(data.ai_decisions, null, 2)}</pre>
      <h2>Audit trail (case events)</h2>
      <pre>{JSON.stringify(data.events, null, 2)}</pre>
    </main>
  );
}
