// The widget has no updater of its own, so the popup points out a newer one.
const WIDGET_VERSION = "2.1.0";

function isOlder(version) {        // version 1 does not report its version
  const [a, b] = [version || "1", WIDGET_VERSION].map((v) => v.split(".").map(Number));
  for (let i = 0; i < 3; i++) if ((a[i] || 0) !== b[i]) return (a[i] || 0) < b[i];
  return false;
}

function color(pct) {
  if (pct < 75) return "#6fcf97";
  if (pct < 90) return "#f2b84b";
  return "#f47c6c";
}

function row(label, value, pct) {
  const el = document.createElement("div");
  el.className = "row";
  el.innerHTML = '<span class="label"></span><span class="pct"></span>';
  el.children[0].textContent = label;
  el.children[1].textContent = value;
  if (pct === undefined) return [el];
  el.children[1].style.color = color(pct);
  const bar = document.createElement("div");
  bar.className = "row";
  bar.innerHTML = '<div class="bar-bg"><div class="bar-fill"></div></div>';
  const fill = bar.querySelector(".bar-fill");
  fill.style.width = `${pct}%`;
  fill.style.background = color(pct);
  return [el, bar];
}

async function load() {
  const el = document.getElementById("content");
  const status = document.createElement("div");
  status.className = "status";
  try {
    const r = await fetch("http://127.0.0.1:9871/status", { signal: AbortSignal.timeout(2000) });
    const d = await r.json();
    const older = isOlder(d.version);
    const download = document.getElementById("downloadBtn");
    download.textContent = "Update widget to " + WIDGET_VERSION;
    download.hidden = !older;
    const rows = [];
    if (d.auth) {
      const pct = Math.round(d.pct);
      rows.push(...row("Current session", `${pct}%`, pct));
      // Widget 2.0 and later also reports these
      if (typeof d.week === "number") rows.push(...row("This week", `${Math.round(d.week)}%`, Math.round(d.week)));
      if (d.credits) rows.push(...row("Extra credits used", d.credits));
    }
    status.textContent = d.auth ? "Widget connected \u2713" : "Open claude.ai and sign in to connect.";
    el.replaceChildren(...rows, status);
  } catch (_) {
    status.textContent = "Widget not running. Start it, or download it below.";
    el.replaceChildren(status);
  }
}

document.getElementById("syncBtn").addEventListener("click", async () => {
  const btn = document.getElementById("syncBtn");
  btn.textContent = "Syncing…";
  const [sk, org] = await Promise.all([
    chrome.cookies.get({ url: "https://claude.ai", name: "sessionKey" }),
    chrome.cookies.get({ url: "https://claude.ai", name: "lastActiveOrg" }),
  ]);
  if (sk && org) {
    const sent = await fetch("http://127.0.0.1:9871/cookies", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sessionKey: sk.value, lastActiveOrg: org.value }),
    }).then((r) => r.ok, () => false);
    btn.textContent = sent ? "Synced ✓" : "Widget not running";
    chrome.runtime.sendMessage("usage").catch(() => {});
    setTimeout(load, 1500);
  } else {
    btn.textContent = "Not logged in to Claude.ai";
  }
  setTimeout(() => btn.textContent = "Sync Now", 2000);
});

document.getElementById("downloadBtn").addEventListener("click", function() {
  chrome.tabs.create({ url: "https://github.com/its-abhishek-agarwal/claude-usage-widget/releases/latest/download/ClaudeTracker.exe" });
});

document.getElementById("kofiBtn").addEventListener("click", function() {
  chrome.tabs.create({ url: "https://ko-fi.com/hiabhishek" });
});

document.getElementById("razorpayBtn").addEventListener("click", async function () {
  const btn = document.getElementById("razorpayBtn");
  btn.disabled = true;
  btn.textContent = "Opening…";
  try {
    const res = await fetch("https://claude-usage-limit-tracker.vercel.app/api/create-order", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ amount: 9900, currency: "INR" }),
    });
    if (!res.ok) throw new Error("create-order " + res.status);
    const d = await res.json();
    const url = "https://claude-usage-limit-tracker.vercel.app/checkout.html?order_id=" +
      encodeURIComponent(d.order_id) +
      "&amount=" + encodeURIComponent(d.amount) +
      "&currency=" + encodeURIComponent(d.currency);
    chrome.tabs.create({ url });
  } catch (e) {
    alert("Could not open payment. Please try Ko-fi instead.");
  } finally {
    btn.disabled = false;
    btn.innerHTML = "&#10084; Razorpay";
  }
});

load();
