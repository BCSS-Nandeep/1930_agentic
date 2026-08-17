"use client";

import { useState } from "react";
import { API } from "@/lib/api";

export default function LoginPage() {
  const [username, setUsername] = useState("officer");
  const [password, setPassword] = useState("ChangeMe!Officer123");
  const [error, setError] = useState("");

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    const res = await fetch(`${API}/api/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    if (!res.ok) {
      setError("Invalid credentials");
      return;
    }
    const data = await res.json();
    localStorage.setItem("token", data.access_token);
    localStorage.setItem("role", data.role);
    localStorage.setItem("username", data.username);
    window.location.href = "/dashboard";
  }

  return (
    <main className="wrap">
      <h1>Officer login</h1>
      <form onSubmit={onSubmit} className="card">
        <label>Username<input value={username} onChange={(e) => setUsername(e.target.value)} /></label>
        <label>Password<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} /></label>
        {error ? <p className="error">{error}</p> : null}
        <button className="btn" type="submit">Sign in</button>
        <p className="muted">Local JWT mode. Keycloak is optional when Docker is available. Seed users are in README.</p>
      </form>
    </main>
  );
}
