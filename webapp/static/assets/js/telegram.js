function normalizeBoolean(value) {
  if (typeof value !== "string") {
    return null;
  }
  const normalized = value.trim().toLowerCase();
  if (["1", "true", "yes", "on"].includes(normalized)) {
    return true;
  }
  if (["0", "false", "no", "off"].includes(normalized)) {
    return false;
  }
  return null;
}

const INIT_DATA_SESSION_KEY = "webapp_telegram_init_data";

function safeSessionStorageGet(key) {
  try {
    return String(window.sessionStorage.getItem(key) || "").trim();
  } catch (_error) {
    return "";
  }
}

function safeSessionStorageSet(key, value) {
  try {
    window.sessionStorage.setItem(key, value);
  } catch (_error) {
    // Ignore storage failures in restricted WebView contexts.
  }
}

function extractLaunchParams(rawValue) {
  let value = String(rawValue || "").trim();
  if (!value) {
    return new URLSearchParams();
  }
  if (value.startsWith("#")) {
    value = value.slice(1);
  }
  const queryIndex = value.indexOf("?");
  if (queryIndex >= 0) {
    value = value.slice(queryIndex + 1);
  }
  if (value.startsWith("&")) {
    value = value.slice(1);
  }
  return new URLSearchParams(value);
}

function resolveInitDataFromLaunchUrl() {
  const fromSearch = extractLaunchParams(window.location.search).get("tgWebAppData");
  if (typeof fromSearch === "string" && fromSearch.trim().length > 0) {
    return fromSearch.trim();
  }
  const fromHash = extractLaunchParams(window.location.hash).get("tgWebAppData");
  if (typeof fromHash === "string" && fromHash.trim().length > 0) {
    return fromHash.trim();
  }
  return "";
}

function resolveDevConfig() {
  const params = new URLSearchParams(window.location.search);
  const modeFromQuery = normalizeBoolean(params.get("dev_mode"));
  const idFromQuery = (params.get("telegram_id") || "").trim();

  if (modeFromQuery === true) {
    window.localStorage.setItem("webapp_dev_mode", "1");
  } else if (modeFromQuery === false) {
    window.localStorage.removeItem("webapp_dev_mode");
    window.localStorage.removeItem("webapp_dev_telegram_id");
  }

  if (idFromQuery) {
    window.localStorage.setItem("webapp_dev_telegram_id", idFromQuery);
  }

  const modeFromStorage = (window.localStorage.getItem("webapp_dev_mode") || "").trim();
  const isDevModeEnabled = modeFromStorage === "1";
  const rawDevTelegramId = (window.localStorage.getItem("webapp_dev_telegram_id") || "").trim();

  return {
    enabled: isDevModeEnabled,
    telegramId: /^\d+$/.test(rawDevTelegramId) ? rawDevTelegramId : null,
  };
}

function getTelegramWebApp() {
  return window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
}

function resolveAuthContext() {
  const devConfig = resolveDevConfig();
  const tg = getTelegramWebApp();
  const telegramObjectDetected = Boolean(tg);
  const initDataFromWebApp = telegramObjectDetected ? String(tg.initData || "").trim() : "";
  const initDataFromLaunchUrl = resolveInitDataFromLaunchUrl();
  const initDataFromSession = safeSessionStorageGet(INIT_DATA_SESSION_KEY);
  const initData = initDataFromWebApp || initDataFromLaunchUrl || initDataFromSession;
  const initDataSource = initDataFromWebApp
    ? "webapp"
    : initDataFromLaunchUrl
      ? "launch_url"
      : initDataFromSession
        ? "session"
        : "none";
  if (initDataFromWebApp) {
    safeSessionStorageSet(INIT_DATA_SESSION_KEY, initDataFromWebApp);
  } else if (initDataFromLaunchUrl) {
    safeSessionStorageSet(INIT_DATA_SESSION_KEY, initDataFromLaunchUrl);
  }
  const initDataPresent = initData.trim().length > 0;
  const platform = telegramObjectDetected ? String(tg.platform || "").trim().toLowerCase() : "";
  const isTelegramUserAgent = /telegram/i.test(String(window.navigator.userAgent || ""));
  const unsafeUser = telegramObjectDetected && tg.initDataUnsafe && tg.initDataUnsafe.user ? tg.initDataUnsafe.user : null;
  const telegramUserId = unsafeUser && Number.isFinite(Number(unsafeUser.id)) ? Number(unsafeUser.id) : null;
  const username = unsafeUser && unsafeUser.username ? String(unsafeUser.username) : null;
  const firstName = unsafeUser && unsafeUser.first_name ? String(unsafeUser.first_name) : null;

  const isTelegramSession = initDataPresent;
  const canUseDevFallback = !isTelegramSession && !isTelegramUserAgent;
  const usingDevAuth = Boolean(canUseDevFallback && devConfig.enabled && devConfig.telegramId);

  return {
    telegramObjectDetected,
    initData,
    initDataPresent,
    telegramUserId,
    username,
    firstName,
    platform,
    isTelegramSession,
    isTelegramUserAgent,
    canUseDevFallback,
    devModeEnabled: devConfig.enabled,
    usingDevAuth,
    devTelegramId: devConfig.telegramId,
    initDataSource,
  };
}

let authContext = resolveAuthContext();

function refreshAuthContext() {
  authContext = resolveAuthContext();
  return authContext;
}

export function initTelegramWebApp() {
  const tg = getTelegramWebApp();

  console.info("[WebApp auth] Telegram object detected", {
    telegram_object_detected: Boolean(tg),
  });

  if (tg) {
    if (typeof tg.ready === "function") {
      tg.ready();
    }
    if (typeof tg.expand === "function") {
      tg.expand();
    }
    if (typeof tg.setHeaderColor === "function") {
      tg.setHeaderColor("#111111");
    }
    if (typeof tg.setBackgroundColor === "function") {
      tg.setBackgroundColor("#0d0c0b");
    }
  }

  const current = refreshAuthContext();

  console.info("[WebApp auth] context", {
    telegram_object_detected: current.telegramObjectDetected,
    init_data_present: current.initDataPresent,
    init_data_length: current.initData.length,
    init_data_source: current.initDataSource,
    telegram_user_id: current.telegramUserId,
    telegram_user_agent: current.isTelegramUserAgent,
    telegram_platform: current.platform || "unknown",
    dev_mode_enabled: current.devModeEnabled,
    using_dev_auth: current.usingDevAuth,
  });

  return current;
}

export function getTelegramAuthContext() {
  return refreshAuthContext();
}

export function isTelegramEnvironment() {
  return refreshAuthContext().isTelegramSession;
}

export function openExternal(url) {
  const tg = getTelegramWebApp();
  if (tg && typeof tg.openLink === "function") {
    tg.openLink(url);
    return;
  }
  window.open(url, "_blank", "noopener,noreferrer");
}

export function openTelegramDeepLink(url) {
  const tg = getTelegramWebApp();
  if (tg && typeof tg.openTelegramLink === "function") {
    tg.openTelegramLink(url);
    if (typeof tg.close === "function") {
      window.setTimeout(() => tg.close(), 250);
    }
    return;
  }
  window.location.href = url;
}
