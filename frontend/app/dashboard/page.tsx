"use client";

import { useEffect, useState } from "react";
import { API, api, token } from "@/lib/api";

type Overview = {
  total_calls: number;
  total_cases: number;
  critical_cases: number;
  high_priority: number;
  pending_review: number;
  completed: number;
};

type CaseRow = {
  id: string;
  case_number: string;
  fraud_type: string;
  amount: number | null;
  priority: string;
  created_at: string;
  status: string;
  assigned_officer_id: string | null;
};

export default function Dashboard() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [cases, setCases] = useState<CaseRow[]>([]);
  const [live, setLive] = useState("connecting…");

  useEffect(() => {
    if (!token()) {
      window.location.href = "/login";
      return;
    }
    api("/api/overview").then(setOverview);
    api("/api/cases").then(setCases);
    const t = token();
    const es = new EventSource(`${API}/api/events/stream?access_token=${t}`);
    es.addEventListener("case.created", () => {
      setLive("sse case.created");
      api("/api/overview").then(setOverview);
      api("/api/cases").then(setCases);
    });
    es.onopen = () => setLive("sse connected");
    const id = setInterval(() => {
      api("/api/overview").then(setOverview);
      api("/api/cases").then(setCases);
    }, 4000);
    return () => {
      es.close();
      clearInterval(id);
    };
  }, []);

  return (
    <main className="wrap">
      <div className="nav">
        <h1>Officer dashboard</h1>
        <div className="row">
          <span className="muted">{live}</span>
          <a className="btn secondary" href="/call">Call console</a>
          <button className="btn secondary" onClick={() => { localStorage.clear(); window.location.href = "/login"; }}>Logout</button>
        </div>
      </div>
      <div className="grid">
        {overview && Object.entries({
          "Total Calls": overview.total_calls,
          "Total Cases": overview.total_cases,
          "Critical": overview.critical_cases,
          "High Priority": overview.high_priority,
          "Pending Review": overview.pending_review,
          "Completed": overview.completed,
        }).map(([k, v]) => (
          <div className="stat" key={k}><span className="muted">{k}</span><b>{v}</b></div>
        ))}
      </div>
      <h2>Case queue</h2>
      <table>
        <thead>
          <tr>
            <th>Case ID</th><th>Fraud Type</th><th>Amount</th><th>Priority</th><th>Created</th><th>Status</th>
          </tr>
        </thead>
        <tbody>
          {cases.map((c) => (
            <tr key={c.id}>
              <td><a href={`/cases/${c.id}`}>{c.case_number}</a></td>
              <td>{c.fraud_type}</td>
              <td>{c.amount == null ? "—" : `₹${c.amount}`}</td>
              <td className={`prio-${c.priority}`}>{c.priority}</td>
              <td>{c.created_at?.slice(0, 19)}</td>
              <td>{c.status}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </main>
  );
}
