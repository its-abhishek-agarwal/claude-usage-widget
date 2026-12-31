const WIDGET_COOKIES = "http://127.0.0.1:9871/cookies";
const WIDGET_STATUS  = "http://127.0.0.1:9871/status";
const WIDGET_REG     = "http://127.0.0.1:9871/register";
const HOST_NAME      = "com.claude.tracker";
const ALARM_NAME     = "claude_cookie_sync";
const SYNC_MINS      = 5;
const WIDGET_WANTED  = "http://127.0.0.1:9871/wanted";
const WIDGET_USAGE   = "http://127.0.0.1:9871/usage";
const CLAUDE_API     = "https://claude.ai/api/organizations";
const USAGE_ALARM    = "claude_usage";
const USAGE_MINS     = 0.5;       // only asks the widget; the widget says when to ask claude.ai

// ── Native Messaging (launches widget if not running) ─────────────────────────

function launchViaHost() {
  try {
    const port = chrome.runtime.connectNative(HOST_NAME);
    port.onDisconnect.addListener(() => {
      if (chrome.runtime.lastError) {
        // Host not registered yet — widget must already be running from startup
        console.log("[Claude] Native host not registered:", chrome.runtime.lastError.message);
      }
    });
    // The host answers once the widget is up. Close the channel then, so the
    // host process does not stay in memory.
    port.onMessage.addListener(() => port.disconnect());
  } catch (e) {
    console.log("[Claude] Native messaging unavailable:", e);
  }
}

// ── Cookie sync via HTTP ──────────────────────────────────────────────────────

async function syncCookies(retry = true) {
  const [sk, org] = await Promise.all([
    chrome.cookies.get({ url: "https://claude.ai", name: "sessionKey" }),
    chrome.cookies.get({ url: "https://claude.ai", name: "lastActiveOrg" }),
  ]);
  if (!sk || !org) return;

  const payload = { sessionKey: sk.value, lastActiveOrg: org.value };

  try {
    await fetch(WIDGET_COOKIES, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  } catch (_) {
    // Widget not running — try to launch via native messaging
    launchViaHost();
    // Send the login as soon as it has started, not at the next 5-minute sync
    if (retry) setTimeout(() => syncCookies(false), 8000);
  }
}

// ── Usage: fetched here, because claude.ai often refuses requests from the widget ─

async function claude(path) {
  const r = await fetch(CLAUDE_API + path, { credentials: "include", headers: { Accept: "application/json" } });
  if (!r.ok) throw r.status;
  return r.json();
}

let sending = false;

async function sendUsage() {
  if (sending) return;
  sending = true;
  try {
    const sk = await chrome.cookies.get({ url: "https://claude.ai", name: "sessionKey" });
    if (!sk) return;                      // not signed in here
    const asked = await fetch(WIDGET_WANTED);
    if (!asked.ok) return;                // widget older than 2.1
    const want = await asked.json();
    if (!want.due) return;
    const org = want.org || (await chrome.cookies.get({ url: "https://claude.ai", name: "lastActiveOrg" }))?.value;
    if (!org) return;

    const report = { org };
    try {
      report.usage = await claude(`/${org}/usage`);
    } catch (status) {
      report.error = typeof status === "number" ? status : 0;
    }
    if (report.usage && want.accounts) {
      try {                               // only what the widget needs to name each plan
        report.accounts = (await claude("")).map(({ uuid, capabilities, rate_limit_tier, raven_type }) =>
          ({ uuid, capabilities, rate_limit_tier, raven_type }));
      } catch (_) { /* asked again next time */ }
    }
    await fetch(WIDGET_USAGE, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(report),
    });
  } catch (_) {
    // Widget not running. syncCookies starts it.
  } finally {
    sending = false;
  }
}

chrome.runtime.onMessage.addListener((message) => { if (message === "usage") sendUsage(); });

// ── Register this extension's ID with the widget ──────────────────────────────

async function registerWithWidget() {
  try {
    await fetch(`${WIDGET_REG}?id=${chrome.runtime.id}`, { method: "GET" });
  } catch (_) { /* widget may not be running yet */ }
}

// ── On first install: launch widget + open welcome tab ────────────────────────

chrome.runtime.onInstalled.addListener(async ({ reason }) => {
  if (reason !== "install") start();
  if (reason === "install") {
    // Try to launch via native messaging (works after installer has run)
    launchViaHost();
    // Wait a moment then sync cookies
    setTimeout(syncCookies, 2000);
    // Register extension ID with widget so it can update native host manifest
    setTimeout(registerWithWidget, 3000);
    // Open welcome / status page
    chrome.tabs.create({ url: chrome.runtime.getURL("installed.html") });
  }
});

// ── Sync on every Claude.ai navigation ───────────────────────────────────────

chrome.webNavigation?.onCompleted.addListener(
  (details) => { if (details.url.startsWith("https://claude.ai")) syncCookies().then(sendUsage); }
);

// ── Sync when sessionKey or lastActiveOrg cookie changes ─────────────────────

chrome.cookies.onChanged.addListener(({ cookie, removed }) => {
  if (cookie.domain.includes("claude.ai") &&
      (cookie.name === "sessionKey" || cookie.name === "lastActiveOrg")) {
    if (!removed) syncCookies();
  }
});

// ── Periodic alarms ───────────────────────────────────────────────────────────

// This file runs again each time the browser wakes it. Creating an alarm again would restart its countdown.
async function ensureAlarm(name, periodInMinutes) {
  const alarm = await chrome.alarms.get(name);
  if (alarm?.periodInMinutes !== periodInMinutes) chrome.alarms.create(name, { periodInMinutes });
}
ensureAlarm(ALARM_NAME, SYNC_MINS);
ensureAlarm(USAGE_ALARM, USAGE_MINS);

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === USAGE_ALARM) sendUsage();
  if (alarm.name === ALARM_NAME) {
    syncCookies();
    registerWithWidget();
  }
});

// ── Sync on browser start ─────────────────────────────────────────────────────

// Not on every wake: that would bring back a widget the user just closed.
function start() {
  syncCookies().then(sendUsage);
  registerWithWidget();
}
chrome.runtime.onStartup.addListener(start);
