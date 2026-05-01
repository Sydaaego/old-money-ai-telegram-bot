import { createRoot } from "https://esm.sh/react-dom@18.3.1/client";

import { ApiError, api, initializeApiClient } from "./api.js";
import { React, html } from "./lib.js";
import { getTelegramAuthContext, initTelegramWebApp, openExternal, openTelegramDeepLink } from "./telegram.js?v=20260430-1";
import { BalanceBadge } from "./components/BalanceBadge.js";
import { EmptyState } from "./components/EmptyState.js";
import { ErrorState } from "./components/ErrorState.js";
import { GenerationProgress } from "./components/GenerationProgress.js";
import { HistoryGrid } from "./components/HistoryGrid.js";
import { ResultViewer } from "./components/ResultViewer.js";
import { TemplateGrid } from "./components/TemplateGrid.js";
import { UploadDropzone } from "./components/UploadDropzone.js";

const TAB_TEMPLATES = "templates";
const TAB_HISTORY = "history";
const TAB_PROFILE = "profile";
const TOP_TABS = new Set([TAB_TEMPLATES, TAB_HISTORY, TAB_PROFILE]);
const START_VIEW = new URLSearchParams(window.location.search).get("purchase") === "1" ? TAB_PROFILE : TAB_TEMPLATES;
const VIEW_TEMPLATE_DETAILS = "template_details";
const VIEW_PROGRESS = "progress";
const VIEW_RESULT = "result";
const PAYMENT_STATE_IDLE = "idle";
const PAYMENT_STATE_LOADING = "loading";
const PAYMENT_STATE_CREATED = "created";
const PAYMENT_STATE_WAITING = "waiting";
const PAYMENT_STATE_SUCCESS = "success";
const PAYMENT_STATE_FAILURE = "failure";

function sleep(ms) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function isEnoughBalanceError(message) {
  return message.includes("Not enough balance") || message.includes("402");
}

function isBusyError(message) {
  return message.includes("already in progress") || message.includes("409");
}

function isAuthError(error) {
  return error instanceof ApiError && [401, 403].includes(Number(error.status));
}

function isMissingTelegramDataError(error) {
  const message = String(error && error.message ? error.message : "");
  return message.includes("Не удалось получить данные Telegram");
}

function normalizeLoadError(error, section) {
  if (isMissingTelegramDataError(error)) {
    return "Не удалось получить данные Telegram. Открой приложение через кнопку в боте.";
  }
  if (isAuthError(error)) {
    return "Ошибка Telegram-авторизации. Открой приложение через кнопку в боте.";
  }

  if (section === "templates") {
    return "Не удалось загрузить шаблоны. Проверь подключение и попробуй снова.";
  }
  if (section === "history") {
    return "Не удалось загрузить историю. Проверь подключение и попробуй снова.";
  }
  if (section === "profile") {
    return "Профиль временно недоступен. Попробуй обновить.";
  }
  if (section === "balance") {
    return "Баланс временно недоступен. Попробуй обновить.";
  }
  return "Не удалось загрузить данные. Попробуй обновить экран.";
}

function normalizeGenerationError(error) {
  const message = String(error && error.message ? error.message : "");
  if (isMissingTelegramDataError(error) || isAuthError(error)) {
    return "Ошибка Telegram-авторизации. Открой приложение через кнопку в боте.";
  }
  if (isEnoughBalanceError(message)) {
    return "Недостаточно генераций. Пополни баланс и попробуй снова.";
  }
  if (isBusyError(message)) {
    return "⏳ Подожди, предыдущая генерация ещё выполняется.";
  }
  return "Не удалось выполнить генерацию. Мы вернули генерацию на баланс, попробуй другой запрос.";
}

function normalizePaymentError(error) {
  if (isMissingTelegramDataError(error) || isAuthError(error)) {
    return "Ошибка Telegram-авторизации. Открой приложение через кнопку в боте.";
  }
  return "Не удалось выполнить операцию с платежом. Попробуй снова.";
}

function isLikelyIOSDevice() {
  const ua = String(window.navigator.userAgent || "").toLowerCase();
  return ua.includes("iphone") || ua.includes("ipad") || ua.includes("ipod");
}

function formatRub(amount) {
  const value = Number(amount);
  if (!Number.isFinite(value)) {
    return "--";
  }
  return `${value.toLocaleString("ru-RU")} ₽`;
}

function formatDateTime(dateIso) {
  if (!dateIso) {
    return "—";
  }
  const parsed = new Date(dateIso);
  if (Number.isNaN(parsed.getTime())) {
    return "—";
  }
  return parsed.toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function enrichHistoryItems(items) {
  return (items || []).map((item) => ({
    ...item,
    result_image_url: item.result_image_url ? api.withAuthQuery(item.result_image_url) : null,
  }));
}

function hasAuthenticatedApiContext(authContext) {
  return Boolean(authContext && (authContext.isTelegramSession || authContext.usingDevAuth));
}

async function pollGeneration(generationId, onProgress) {
  const maxAttempts = 120;
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    const item = await api.getGeneration(generationId);
    onProgress(item);

    if (item.status === "completed" || item.status === "failed") {
      return {
        ...item,
        result_image_url: item.result_image_url ? api.withAuthQuery(item.result_image_url) : null,
      };
    }

    await sleep(2000);
  }
  throw new Error("Generation polling timeout");
}

function LoadingSkeleton() {
  return html`
    <section className="skeleton-grid">
      ${Array.from({ length: 6 }).map((_, idx) => html`<div key=${idx} className="skeleton-card"></div>`)}
    </section>
  `;
}

function LoadingStateCard({ title = "Загружаем данные", description = "Подожди пару секунд..." }) {
  return html`
    <section className="state-card loading-state">
      <div className="loading-state__spinner" aria-hidden="true"></div>
      <h3>${title}</h3>
      <p>${description}</p>
    </section>
  `;
}

function PaymentStatusPanel({ state, selectedPackage, paymentMessage, confirmationUrl, onOpenPayment, onCheckStatus, onDismiss }) {
  if (state === PAYMENT_STATE_IDLE) {
    return null;
  }

  const packageTitle = selectedPackage ? selectedPackage.title : "Пакет";
  const waiting = state === PAYMENT_STATE_CREATED || state === PAYMENT_STATE_WAITING;
  const success = state === PAYMENT_STATE_SUCCESS;
  const failure = state === PAYMENT_STATE_FAILURE;
  const loading = state === PAYMENT_STATE_LOADING;

  return html`
    <section className="payment-state-card">
      <h3>Оплата: ${packageTitle}</h3>
      <p>${paymentMessage}</p>
      ${loading ? html`<div className="progress-ring" aria-hidden="true"></div>` : null}
      <div className="payment-state-actions">
        ${confirmationUrl && waiting
          ? html`<button className="btn btn-primary" onClick=${onOpenPayment}>Открыть оплату</button>`
          : null}
        ${waiting ? html`<button className="btn btn-secondary" onClick=${onCheckStatus}>Проверить статус</button>` : null}
        ${success || failure ? html`<button className="btn btn-ghost" onClick=${onDismiss}>Закрыть</button>` : null}
      </div>
    </section>
  `;
}

function App() {
  const [authContext, setAuthContext] = React.useState(getTelegramAuthContext);
  const [isAuthReady, setIsAuthReady] = React.useState(false);
  const [view, setView] = React.useState(START_VIEW);
  const [isBootLoading, setIsBootLoading] = React.useState(true);
  const [isBusy, setIsBusy] = React.useState(false);
  const [isTemplateLoading, setIsTemplateLoading] = React.useState(false);
  const [isTemplatesLoading, setIsTemplatesLoading] = React.useState(false);
  const [isHistoryLoading, setIsHistoryLoading] = React.useState(false);
  const [isProfileLoading, setIsProfileLoading] = React.useState(false);

  const [templates, setTemplates] = React.useState([]);
  const [historyItems, setHistoryItems] = React.useState([]);
  const [balance, setBalance] = React.useState(null);
  const [profile, setProfile] = React.useState(null);

  const [selectedTemplate, setSelectedTemplate] = React.useState(null);
  const [selectedFile, setSelectedFile] = React.useState(null);
  const [selectedFilePreview, setSelectedFilePreview] = React.useState(null);

  const [generationProgress, setGenerationProgress] = React.useState({ id: null, status: "submitted" });
  const [resultItem, setResultItem] = React.useState(null);

  const [packages, setPackages] = React.useState([]);
  const [selectedPackage, setSelectedPackage] = React.useState(null);
  const [activePaymentId, setActivePaymentId] = React.useState(null);
  const [paymentState, setPaymentState] = React.useState(PAYMENT_STATE_IDLE);
  const [paymentMessage, setPaymentMessage] = React.useState("");
  const [paymentConfirmationUrl, setPaymentConfirmationUrl] = React.useState("");

  const [templatesError, setTemplatesError] = React.useState("");
  const [historyError, setHistoryError] = React.useState("");
  const [profileError, setProfileError] = React.useState("");
  const [balanceError, setBalanceError] = React.useState("");
  const [packagesError, setPackagesError] = React.useState("");
  const [errorText, setErrorText] = React.useState("");
  const [noticeText, setNoticeText] = React.useState("");

  React.useEffect(() => {
    const initialAuthContext = getTelegramAuthContext();
    console.info("[WebApp entry] init", {
      initial_url: window.location.href,
      start_view: START_VIEW,
      telegram_object_detected: initialAuthContext.telegramObjectDetected,
      init_data_present: initialAuthContext.initDataPresent,
      auth_resolved: initialAuthContext.isTelegramSession || initialAuthContext.usingDevAuth,
    });
  }, []);

  React.useEffect(() => {
    let isCancelled = false;
    let attempts = 0;

    const hydrateAuth = () => {
      if (isCancelled) {
        return;
      }

      const nextAuth = initTelegramWebApp();
      setAuthContext(nextAuth);

      const authReady = hasAuthenticatedApiContext(nextAuth);
      const needsInitRetry =
        !authReady &&
        !nextAuth.usingDevAuth &&
        (nextAuth.telegramObjectDetected || nextAuth.isTelegramUserAgent);
      if (needsInitRetry) {
        attempts += 1;
        window.setTimeout(hydrateAuth, 250);
        return;
      }

      console.info("[WebApp auth] resolved state", {
        attempts,
        init_data_present: nextAuth.initDataPresent,
        init_data_length: nextAuth.initData.length,
        auth_resolved: nextAuth.isTelegramSession || nextAuth.usingDevAuth,
        telegram_object_detected: nextAuth.telegramObjectDetected,
      });
      if (authReady) {
        initializeApiClient(nextAuth);
        setIsAuthReady(true);
      }
    };

    hydrateAuth();
    return () => {
      isCancelled = true;
    };
  }, []);

  React.useEffect(
    () => () => {
      if (selectedFilePreview) {
        URL.revokeObjectURL(selectedFilePreview);
      }
    },
    [selectedFilePreview],
  );

  const refreshTemplates = React.useCallback(async () => {
    setIsTemplatesLoading(true);
    const authSnapshot = getTelegramAuthContext();
    console.info("[WebApp templates] request started", {
      request_path: "/api/templates",
      current_view: TAB_TEMPLATES,
      init_data_present: authSnapshot.initDataPresent,
      auth_resolved: authSnapshot.isTelegramSession || authSnapshot.usingDevAuth,
    });
    try {
      const payload = await api.getTemplates();
      setTemplates(payload.templates || []);
      setTemplatesError("");
      console.info("[WebApp templates] request success", {
        templates_count: Array.isArray(payload.templates) ? payload.templates.length : 0,
      });
      return payload;
    } catch (error) {
      setTemplatesError(normalizeLoadError(error, "templates"));
      console.error("[WebApp templates] request failed", {
        message: String(error && error.message ? error.message : "unknown error"),
        detail: error && error.detail ? String(error.detail) : "",
        status: error && error.status ? Number(error.status) : 0,
      });
      throw error;
    } finally {
      setIsTemplatesLoading(false);
    }
  }, []);

  const refreshHistory = React.useCallback(async () => {
    setIsHistoryLoading(true);
    try {
      const payload = await api.getHistory();
      setHistoryItems(enrichHistoryItems(payload.items || []));
      setHistoryError("");
      return payload;
    } catch (error) {
      setHistoryError(normalizeLoadError(error, "history"));
      throw error;
    } finally {
      setIsHistoryLoading(false);
    }
  }, []);

  const refreshBalance = React.useCallback(async () => {
    try {
      const payload = await api.getBalance();
      setBalance(payload.generation_balance);
      setBalanceError("");
      return payload;
    } catch (error) {
      setBalanceError(normalizeLoadError(error, "balance"));
      throw error;
    }
  }, []);

  const refreshProfile = React.useCallback(async () => {
    setIsProfileLoading(true);
    try {
      const payload = await api.getProfile();
      setProfile(payload);
      setProfileError("");
      return payload;
    } catch (error) {
      setProfileError(normalizeLoadError(error, "profile"));
      throw error;
    } finally {
      setIsProfileLoading(false);
    }
  }, []);

  const refreshPackages = React.useCallback(async () => {
    try {
      const payload = await api.getProducts();
      const items = Array.isArray(payload.items) ? payload.items : [];
      setPackages(items);
      setPackagesError("");
      return payload;
    } catch (error) {
      setPackagesError("Не удалось загрузить пакеты. Попробуй снова.");
      throw error;
    }
  }, []);

  const bootstrap = React.useCallback(async () => {
    if (!isAuthReady) {
      return;
    }

    const currentAuth = getTelegramAuthContext();
    setAuthContext(currentAuth);

    if (!hasAuthenticatedApiContext(currentAuth)) {
      return;
    }

    setIsBootLoading(true);
    setErrorText("");
    setTemplatesError("");
    setHistoryError("");
    setProfileError("");
    setBalanceError("");
    setPackagesError("");
    try {
      const startupTasks = [refreshTemplates()];

      if (START_VIEW === TAB_HISTORY) {
        startupTasks.push(refreshHistory());
      } else if (START_VIEW === TAB_PROFILE) {
        startupTasks.push(refreshBalance(), refreshProfile(), refreshPackages());
      } else {
        startupTasks.push(refreshBalance());
      }

      await Promise.allSettled(startupTasks);
    } finally {
      setIsBootLoading(false);
    }
  }, [isAuthReady, refreshBalance, refreshHistory, refreshPackages, refreshProfile, refreshTemplates]);

  React.useEffect(() => {
    let cancelled = false;

    (async () => {
      if (cancelled || !isAuthReady) {
        return;
      }
      await bootstrap();
    })();

    return () => {
      cancelled = true;
    };
  }, [bootstrap, isAuthReady]);

  const clearSelectedFile = React.useCallback(() => {
    if (selectedFilePreview) {
      URL.revokeObjectURL(selectedFilePreview);
    }
    setSelectedFile(null);
    setSelectedFilePreview(null);
  }, [selectedFilePreview]);

  const handleFileSelected = React.useCallback(
    (file) => {
      if (selectedFilePreview) {
        URL.revokeObjectURL(selectedFilePreview);
      }
      const nextPreview = URL.createObjectURL(file);
      setSelectedFile(file);
      setSelectedFilePreview(nextPreview);
    },
    [selectedFilePreview],
  );

  const openTemplate = React.useCallback(
    (template) => {
      if (selectedFilePreview) {
        URL.revokeObjectURL(selectedFilePreview);
      }
      setSelectedFile(null);
      setSelectedFilePreview(null);
      setNoticeText("");
      setErrorText("");
      setIsTemplateLoading(false);
      setView(VIEW_TEMPLATE_DETAILS);
      setResultItem(null);
      setSelectedTemplate(template);
    },
    [selectedFilePreview],
  );

  const handleGenerate = React.useCallback(async () => {
    if (!selectedTemplate || isBusy) {
      return;
    }

    const requiresPhoto = selectedTemplate.requires_photo !== false;
    if (requiresPhoto && !selectedFile) {
      setErrorText("Загрузи фото перед запуском генерации.");
      return;
    }

    setErrorText("");
    setNoticeText("");
    setIsBusy(true);
    setView(VIEW_PROGRESS);

    try {
      const created = await api.generateFromTemplate({
        templateSlug: selectedTemplate.slug,
        file: selectedFile,
      });

      setGenerationProgress({ id: created.generation_id, status: created.status || "pending" });
      if (Number.isFinite(created.balance)) {
        setBalance(created.balance);
      }

      const finalItem = await pollGeneration(created.generation_id, (next) => {
        setGenerationProgress({ id: next.id, status: next.status || "processing" });
      });

      if (finalItem.status === "failed") {
        throw new Error("Generation failed");
      }

      setResultItem(finalItem);
      await Promise.allSettled([refreshHistory(), refreshBalance(), refreshProfile()]);
      setView(VIEW_RESULT);
    } catch (error) {
      setErrorText(normalizeGenerationError(error));
      setView(VIEW_TEMPLATE_DETAILS);
    } finally {
      setIsBusy(false);
    }
  }, [isBusy, refreshBalance, refreshHistory, refreshProfile, selectedFile, selectedTemplate]);

  const openHistoryItem = React.useCallback(
    (item) => {
      if (item.status !== "completed" || !item.result_image_url) {
        return;
      }
      setResultItem(item);
      if (item.template_slug) {
        const matched = templates.find((entry) => entry.slug === item.template_slug);
        if (matched) {
          setSelectedTemplate(matched);
        }
      }
      setView(VIEW_RESULT);
      setErrorText("");
    },
    [templates],
  );

  const handleDownloadResult = React.useCallback(async () => {
    if (!resultItem || !resultItem.result_image_url) {
      return;
    }
    if (isLikelyIOSDevice()) {
      setNoticeText("На iPhone фото удобнее скачать из чата с ботом: результат уже отправлен туда отдельным сообщением.");
      return;
    }
    try {
      await api.downloadImage(resultItem.result_image_url, `generation-${resultItem.id}.png`);
    } catch (_error) {
      setErrorText("Не удалось скачать результат. Попробуй снова.");
    }
  }, [resultItem]);

  const handleHistoryDownload = React.useCallback(async (item) => {
    if (!item || !item.result_image_url) {
      return;
    }
    if (isLikelyIOSDevice()) {
      setNoticeText("На iPhone фото удобнее скачать из чата с ботом: результат уже отправлен туда отдельным сообщением.");
      return;
    }
    try {
      await api.downloadImage(item.result_image_url, `generation-${item.id}.png`);
    } catch (_error) {
      setErrorText("Не удалось скачать результат. Попробуй снова.");
    }
  }, []);

  const handleEditInTelegram = React.useCallback((item) => {
    const refineEntryUrl = String((item && item.refine_entry_url) || "").trim();
    if (!refineEntryUrl) {
      setErrorText("Не удалось открыть редактирование в Telegram. Попробуй снова из истории.");
      return;
    }
    setNoticeText("Закрываю приложение. В чате бота напиши, что изменить в выбранном изображении.");
    openTelegramDeepLink(refineEntryUrl);
  }, []);

  const handleRegenerate = React.useCallback(() => {
    if (!resultItem || !resultItem.template_slug) {
      setView(TAB_TEMPLATES);
      return;
    }
    const matched = templates.find((item) => item.slug === resultItem.template_slug);
    if (matched) {
      setSelectedTemplate(matched);
      setView(VIEW_TEMPLATE_DETAILS);
      return;
    }
    setView(TAB_TEMPLATES);
  }, [resultItem, templates]);

  const handleOpenReferral = React.useCallback(() => {
    if (profile && profile.referral_entry_url) {
      openExternal(profile.referral_entry_url);
      return;
    }
    setNoticeText("Реферальный раздел скоро станет доступен.");
  }, [profile]);

  const handleBuyPackage = React.useCallback(
    async (item) => {
      setSelectedPackage(item);
      setPaymentState(PAYMENT_STATE_LOADING);
      setPaymentMessage("Создаем платеж...");
      setPaymentConfirmationUrl("");
      setActivePaymentId(null);
      setErrorText("");
      setNoticeText("");

      try {
        const payload = await api.createPayment({
          packageSlug: item.slug,
          provider: "yookassa",
        });
        const payment = payload && payload.payment ? payload.payment : null;
        if (!payment || !Number.isFinite(payment.id)) {
          throw new Error("payment create failed");
        }

        setActivePaymentId(payment.id);
        window.sessionStorage.setItem("last_payment_id", String(payment.id));
        setPaymentConfirmationUrl(payment.confirmation_url || "");
        setPaymentMessage(payload.status_message || payment.status_message || "Платеж создан.");

        if (payment.status === "succeeded") {
          setPaymentState(PAYMENT_STATE_SUCCESS);
          window.sessionStorage.removeItem("last_payment_id");
          await Promise.allSettled([refreshBalance(), refreshProfile()]);
          return;
        }
        if (payment.status === "canceled" || payment.status === "failed") {
          setPaymentState(PAYMENT_STATE_FAILURE);
          window.sessionStorage.removeItem("last_payment_id");
          return;
        }
        setPaymentState(PAYMENT_STATE_CREATED);
      } catch (error) {
        setPaymentState(PAYMENT_STATE_FAILURE);
        setPaymentMessage(normalizePaymentError(error));
      }
    },
    [refreshBalance, refreshProfile],
  );

  const checkPaymentStatus = React.useCallback(async () => {
    if (!Number.isFinite(activePaymentId)) {
      return;
    }
    setPaymentState(PAYMENT_STATE_WAITING);
    setPaymentMessage("Проверяем статус платежа...");
    try {
      const payload = await api.getPaymentStatus(activePaymentId, true);
      const payment = payload && payload.payment ? payload.payment : null;
      if (!payment) {
        throw new Error("payment status failed");
      }

      setPaymentConfirmationUrl(payment.confirmation_url || "");
      setPaymentMessage(payload.status_message || payment.status_message || "Статус обновлен.");

      if (payment.status === "succeeded") {
        setPaymentState(PAYMENT_STATE_SUCCESS);
        window.sessionStorage.removeItem("last_payment_id");
        await Promise.allSettled([refreshBalance(), refreshProfile()]);
        return;
      }
      if (payment.status === "canceled" || payment.status === "failed") {
        setPaymentState(PAYMENT_STATE_FAILURE);
        window.sessionStorage.removeItem("last_payment_id");
        return;
      }
      setPaymentState(PAYMENT_STATE_WAITING);
    } catch (error) {
      setPaymentState(PAYMENT_STATE_FAILURE);
      setPaymentMessage(normalizePaymentError(error));
    }
  }, [activePaymentId, refreshBalance, refreshProfile]);

  const openPayment = React.useCallback(() => {
    if (!paymentConfirmationUrl) {
      return;
    }
    openExternal(paymentConfirmationUrl);
  }, [paymentConfirmationUrl]);

  const dismissPaymentState = React.useCallback(() => {
    setPaymentState(PAYMENT_STATE_IDLE);
    setPaymentMessage("");
    setPaymentConfirmationUrl("");
    setActivePaymentId(null);
    setSelectedPackage(null);
    window.sessionStorage.removeItem("last_payment_id");
  }, []);

  React.useEffect(() => {
    if (!isAuthReady || Number.isFinite(activePaymentId)) {
      return;
    }
    const rawValue = window.sessionStorage.getItem("last_payment_id");
    const parsedId = Number(rawValue);
    if (!Number.isFinite(parsedId) || parsedId <= 0) {
      return;
    }
    setActivePaymentId(parsedId);
    setPaymentState(PAYMENT_STATE_WAITING);
    setPaymentMessage("Проверяем статус последнего платежа...");
  }, [activePaymentId, isAuthReady]);

  React.useEffect(() => {
    if (!Number.isFinite(activePaymentId)) {
      return undefined;
    }
    if (![PAYMENT_STATE_CREATED, PAYMENT_STATE_WAITING].includes(paymentState)) {
      return undefined;
    }

    const timerId = window.setInterval(() => {
      checkPaymentStatus().catch(() => null);
    }, 6000);

    return () => {
      window.clearInterval(timerId);
    };
  }, [activePaymentId, checkPaymentStatus, paymentState]);

  const navigateTop = React.useCallback(
    (nextView) => {
      setErrorText("");
      setNoticeText("");
      setView(nextView);
      if (!isAuthReady) {
        return;
      }
      if (nextView === TAB_HISTORY) {
        refreshHistory().catch(() => null);
      }
      if (nextView === TAB_PROFILE) {
        Promise.all([refreshBalance(), refreshProfile(), refreshPackages()]).catch(() => null);
      }
    },
    [isAuthReady, refreshBalance, refreshHistory, refreshPackages, refreshProfile],
  );

  const renderTemplates = () => {
    if (isBootLoading || (isTemplatesLoading && templates.length === 0)) {
      return html`<${LoadingSkeleton} />`;
    }
    if (templatesError && templates.length === 0) {
      return html`
        <${ErrorState}
          title="Не удалось загрузить шаблоны"
          description=${templatesError}
          actionLabel="Повторить"
          onAction=${() => refreshTemplates().catch(() => null)}
        />
      `;
    }
    return html`<${TemplateGrid} templates=${templates} onSelect=${openTemplate} />`;
  };

  const renderTemplateDetails = () => {
    if (isTemplateLoading) {
      return html`
        <${EmptyState}
          title="Загружаем шаблон"
          description="Подготовка деталей шаблона..."
        />
      `;
    }

    if (!selectedTemplate) {
      return html`<${EmptyState}
        title="Шаблон не выбран"
        description="Вернись в галерею и выбери стиль."
        actionLabel="К шаблонам"
        onAction=${() => navigateTop(TAB_TEMPLATES)}
      />`;
    }

    const requiresPhoto = selectedTemplate.requires_photo !== false;

    return html`
      <section className="template-details">
        <button className="btn btn-ghost" onClick=${() => navigateTop(TAB_TEMPLATES)}>Назад к шаблонам</button>
        <img className="template-details__preview" src=${selectedTemplate.preview_url} alt=${selectedTemplate.title} />
        <h2>${selectedTemplate.title}</h2>
        <p>${selectedTemplate.description}</p>

        ${requiresPhoto
          ? html`
              <div className="template-details__upload-head">
                <strong>Загрузи фото</strong>
                <span>Мы сохраним лицо и применим выбранный стиль.</span>
              </div>
              <${UploadDropzone}
                file=${selectedFile}
                previewUrl=${selectedFilePreview}
                onSelectFile=${handleFileSelected}
                onClear=${clearSelectedFile}
              />
            `
          : html`<p className="template-details__upload-head">Для этого шаблона фото не требуется.</p>`}

        <button className="btn btn-primary btn-lg" onClick=${handleGenerate} disabled=${isBusy || isTemplateLoading || (requiresPhoto && !selectedFile)}>
          ${isBusy ? "Генерация..." : "Создать результат"}
        </button>
        ${errorText ? html`<p className="inline-error">${errorText}</p>` : null}
      </section>
    `;
  };

  const renderProgress = () => html`
    <${GenerationProgress}
      status=${generationProgress.status}
      generationId=${generationProgress.id}
      onBack=${() => setView(VIEW_TEMPLATE_DETAILS)}
    />
  `;

  const renderResult = () => {
    if (!resultItem || !resultItem.result_image_url) {
      return html`<${EmptyState}
        title="Результат недоступен"
        description="Открой историю или запусти новую генерацию."
        actionLabel="К шаблонам"
        onAction=${() => navigateTop(TAB_TEMPLATES)}
      />`;
    }

    return html`
      <${ResultViewer}
        imageUrl=${resultItem.result_image_url}
        templateTitle=${resultItem.template_title}
        onDownload=${handleDownloadResult}
        onRegenerate=${handleRegenerate}
        onEdit=${() => handleEditInTelegram(resultItem)}
        onBackToTemplates=${() => navigateTop(TAB_TEMPLATES)}
      />
    `;
  };

  const renderHistory = () => {
    if (isBootLoading || (isHistoryLoading && historyItems.length === 0)) {
      return html`
        <${LoadingStateCard}
          title="Загружаем историю"
          description="Собираем последние генерации..."
        />
      `;
    }
    if (historyError && historyItems.length === 0) {
      return html`
        <${ErrorState}
          title="Не удалось загрузить историю"
          description=${historyError}
          actionLabel="Повторить"
          onAction=${() => refreshHistory().catch(() => null)}
        />
      `;
    }
    if (historyItems.length === 0) {
      return html`<${EmptyState}
        title="Пока нет генераций"
        description="Создай первую генерацию во вкладке «Шаблоны»."
        actionLabel="Открыть шаблоны"
        onAction=${() => navigateTop(TAB_TEMPLATES)}
      />`;
    }
    return html`<${HistoryGrid}
      items=${historyItems}
      onSelectItem=${openHistoryItem}
      onDownloadItem=${handleHistoryDownload}
      onEditItem=${handleEditInTelegram}
    />`;
  };

  const renderProfile = () => {
    if ((isBootLoading || isProfileLoading) && !profile) {
      return html`
        <${LoadingStateCard}
          title="Загружаем профиль"
          description="Проверяем баланс, пакеты и статистику..."
        />
      `;
    }
    if (profileError && !profile) {
      return html`
        <${ErrorState}
          title="Не удалось загрузить профиль"
          description=${profileError}
          actionLabel="Повторить"
          onAction=${() => Promise.all([refreshBalance(), refreshProfile(), refreshPackages()]).catch(() => null)}
        />
      `;
    }

    const stats = profile && profile.stats ? profile.stats : null;
    const referral = profile && profile.referral ? profile.referral : null;
    const completedPreview = historyItems.filter((item) => item.status === "completed").slice(0, 3);
    const hasNoBalance = Number.isFinite(balance) && Number(balance) <= 0;

    return html`
      <section className="profile-card">
        <h2>Профиль</h2>
        <p className="profile-note">Создавай стильные AI-изображения и пополняй генерации за пару кликов.</p>

        <section className="profile-section">
          <h3>Баланс</h3>
          <div className="profile-balance-hero">
            <span>Доступно генераций</span>
            <strong>${Number.isFinite(balance) ? balance : "--"}</strong>
          </div>
          ${hasNoBalance ? html`<p className="profile-warning">Купите пакет, чтобы запустить новые генерации.</p>` : null}
          ${balanceError ? html`<p className="inline-error">${balanceError}</p>` : null}
          ${profileError ? html`<p className="inline-error">${profileError}</p>` : null}
          <div className="profile-stats-grid">
            <div className="profile-stat">
              <span>Использовано</span>
              <strong>${stats ? stats.total_generations : "--"}</strong>
            </div>
            <div className="profile-stat">
              <span>Готовых</span>
              <strong>${stats ? stats.completed_generations : "--"}</strong>
            </div>
            <div className="profile-stat">
              <span>Осталось</span>
              <strong>${stats ? stats.remaining_credits : Number.isFinite(balance) ? balance : "--"}</strong>
            </div>
          </div>
        </section>

        <section className="profile-section">
          <div className="section-heading">
            <h3>Пакеты</h3>
            <p>Пополняй баланс пакетами и генерируй без ограничений по стилям.</p>
          </div>
          ${packagesError ? html`<p className="inline-error">${packagesError}</p>` : null}
          ${packages.length === 0
            ? html`<p className="profile-note">Каталог пакетов загружается...</p>`
            : html`
                <div className="package-grid">
                  ${packages.map(
                    (item) => html`
                      <article key=${item.slug} className=${`package-card ${item.badge ? "package-card--featured" : ""}`}>
                        ${item.badge ? html`<span className="package-card__badge">${item.badge}</span>` : null}
                        <h4>${item.title}</h4>
                        <p className="package-card__gens">${item.generation_count} генераций</p>
                        <p className="package-card__price">${formatRub(item.price_rub)}</p>
                        <p className="package-card__desc">${item.description}</p>
                        <button className="btn btn-secondary" onClick=${() => handleBuyPackage(item)}>Купить</button>
                      </article>
                    `,
                  )}
                </div>
              `}
          <p className="profile-note">Оплата проходит через YooKassa (test mode).</p>
          <${PaymentStatusPanel}
            state=${paymentState}
            selectedPackage=${selectedPackage}
            paymentMessage=${paymentMessage}
            confirmationUrl=${paymentConfirmationUrl}
            onOpenPayment=${openPayment}
            onCheckStatus=${checkPaymentStatus}
            onDismiss=${dismissPaymentState}
          />
        </section>

        <section className="profile-section">
          <h3>Пригласи друга</h3>
          <p>${profile && profile.invite_rewards_info ? profile.invite_rewards_info : "Приглашай друзей и получай бонусные генерации."}</p>
          ${referral
            ? html`
                <div className="profile-referral-card">
                  <div>
                    <strong>Приглашено:</strong> ${referral.invited_users_total || 0}
                  </div>
                  <div>
                    <strong>Конверсий:</strong> ${referral.converted_users_total || 0}
                  </div>
                  <p className="profile-referral-link">${referral.referral_link || "—"}</p>
                  <button
                    className="btn btn-ghost"
                    onClick=${async () => {
                      const link = String((referral && referral.referral_link) || "").trim();
                      if (!link) {
                        setNoticeText("Реферальная ссылка пока недоступна.");
                        return;
                      }
                      try {
                        if (navigator.clipboard && navigator.clipboard.writeText) {
                          await navigator.clipboard.writeText(link);
                          setNoticeText("Реферальная ссылка скопирована.");
                        } else {
                          setNoticeText(`Скопируй ссылку вручную: ${link}`);
                        }
                      } catch (_error) {
                        setNoticeText(`Скопируй ссылку вручную: ${link}`);
                      }
                    }}
                  >
                    Скопировать ссылку
                  </button>
                </div>
              `
            : null}
          <button className="btn btn-secondary" onClick=${handleOpenReferral}>Открыть реферальный раздел</button>
        </section>

        <section className="profile-section">
          <h3>История генераций</h3>
          ${completedPreview.length > 0
            ? html`
                <div className="profile-history-preview">
                  ${completedPreview.map(
                    (item) => html`
                      <button key=${item.id} className="profile-history-item" onClick=${() => openHistoryItem(item)}>
                        <span>${item.template_title || "Генерация"}</span>
                        <small>${formatDateTime(item.created_at)}</small>
                      </button>
                    `,
                  )}
                </div>
              `
            : html`<p>История пока пуста.</p>`}
          <button className="btn btn-ghost" onClick=${() => navigateTop(TAB_HISTORY)}>Открыть вкладку История</button>
        </section>

        <button className="btn btn-ghost" onClick=${() => Promise.all([refreshBalance(), refreshProfile(), refreshPackages()]).catch(() => null)}>
          Обновить профиль
        </button>
        <p className="profile-help-note">Нужна помощь? Если что-то не работает, напиши в поддержку в Telegram.</p>
      </section>
    `;
  };

  let content = null;
  if (view === TAB_TEMPLATES) {
    content = renderTemplates();
  } else if (view === VIEW_TEMPLATE_DETAILS) {
    content = renderTemplateDetails();
  } else if (view === VIEW_PROGRESS) {
    content = renderProgress();
  } else if (view === VIEW_RESULT) {
    content = renderResult();
  } else if (view === TAB_HISTORY) {
    content = renderHistory();
  } else if (view === TAB_PROFILE) {
    content = renderProfile();
  }

  return html`
    <main className="app-shell">
      <header className="app-header">
        <div>
          <p className="app-subtitle">TG Image Lab // V1.0</p>
          <h1>Silver Surf Studio</h1>
        </div>
        <${BalanceBadge} balance=${balance} onOpenProfile=${() => navigateTop(TAB_PROFILE)} />
      </header>

      <nav className="top-nav">
        <button className=${`top-nav__btn ${view === TAB_TEMPLATES ? "active" : ""}`} onClick=${() => navigateTop(TAB_TEMPLATES)}>Шаблоны</button>
        <button className=${`top-nav__btn ${view === TAB_HISTORY ? "active" : ""}`} onClick=${() => navigateTop(TAB_HISTORY)}>История</button>
        <button className=${`top-nav__btn ${view === TAB_PROFILE ? "active" : ""}`} onClick=${() => navigateTop(TAB_PROFILE)}>Профиль</button>
      </nav>

      ${authContext && authContext.usingDevAuth ? html`<div className="dev-hint">Режим браузера: dev авторизация.</div>` : null}

      ${noticeText ? html`<div className="notice-box">${noticeText}</div>` : null}

      <section className="app-content">${content}</section>

      ${TOP_TABS.has(view)
        ? html`
            <nav className="bottom-nav">
              <button className=${`bottom-nav__btn ${view === TAB_TEMPLATES ? "active" : ""}`} onClick=${() => navigateTop(TAB_TEMPLATES)}>Шаблоны</button>
              <button className=${`bottom-nav__btn ${view === TAB_HISTORY ? "active" : ""}`} onClick=${() => navigateTop(TAB_HISTORY)}>История</button>
              <button className=${`bottom-nav__btn ${view === TAB_PROFILE ? "active" : ""}`} onClick=${() => navigateTop(TAB_PROFILE)}>Профиль</button>
            </nav>
          `
        : null}
    </main>
  `;
}

const rootElement = document.getElementById("root");
const root = createRoot(rootElement);
root.render(html`<${App} />`);
