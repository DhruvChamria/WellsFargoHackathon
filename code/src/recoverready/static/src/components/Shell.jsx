"use client";

import { useEffect, useState } from "react";

export default function Shell({ design = false, runId, children, toast }) {
  const [dark, setDark] = useState(false);
  const [savedQuery, setSavedQuery] = useState("");
  useEffect(() => {
    let next = window.matchMedia("(prefers-color-scheme: dark)").matches;
    try { next = (localStorage.getItem("recoverready-theme") || (next ? "dark" : "light")) === "dark"; }
    catch { /* Browser storage is optional. */ }
    document.documentElement.dataset.theme = next ? "dark" : "light";
    setDark(next);
    if (design) setSavedQuery(window.location.search);
  }, [design]);

  function toggleTheme() {
    const next = !dark;
    const value = next ? "dark" : "light";
    document.documentElement.dataset.theme = value;
    setDark(next);
    try { localStorage.setItem("recoverready-theme", value); }
    catch { /* Browser storage is optional. */ }
  }

  const query = design ? savedQuery : runId ? "?run=" + encodeURIComponent(runId) : "";
  return <>
    <a className="skip" href="#main">Skip to content</a>
    <div className="shell">
      <header className="rail">
        <a className="brand" href="/">
          <span className="brand-mark" aria-hidden="true"><i /><i /><i /></span>
          <strong>RecoverReady</strong>
        </a>
        <nav aria-label="Main navigation">
          <a id="workspace-link" href={"/" + query} aria-current={design ? undefined : "page"}>Field Report</a>
          <a href={"/console" + query}>Recovery console</a>
          <a id="design-link" href={"/design" + query} aria-current={design ? "page" : undefined}>Design system</a>
        </nav>
        <div className="rail-tools">
          <p className="mode">Synthetic sandbox</p>
          <button id="theme-toggle" type="button" aria-pressed={dark} onClick={toggleTheme}>Dark theme</button>
        </div>
      </header>
      <div className="workspace">
        <main id="main" tabIndex={-1}>{children}</main>
      </div>
    </div>
    <p id="toast" className="toast" role="status" hidden={!toast?.visible}>{toast?.message}</p>
  </>;
}
