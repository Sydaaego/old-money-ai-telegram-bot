const API_BASE = "/api";
const TELEGRAM_INIT_DATA_HEADER = "X-Telegram-Init-Data";
const DEV_TELEGRAM_ID_HEADER = "X-Dev-Telegram-Id";
const MISSING_TELEGRAM_DATA_MESSAGE = "\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u043f\u043e\u043b\u0443\u0447\u0438\u0442\u044c \u0434\u0430\u043d\u043d\u044b\u0435 Telegram. \u041e\u0442\u043a\u0440\u043e\u0439 \u043f\u0440\u0438\u043b\u043e\u0436\u0435\u043d\u0438\u0435 \u0447\u0435\u0440\u0435\u0437 \u043a\u043d\u043e\u043f\u043a\u0443 \u0432 \u0431\u043e\u0442\u0435.";

let apiAuthContext = {
  initData: "",
  devTelegramId: null,
};

export class ApiError extends Error {
  constructor(message, { status = 0, detail = "" } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export function initializeApiClient(authContext) {
  const initData = String((authContext && authContext.initData) || "");
  const devTelegramId =
    authContext && authContext.usingDevAuth && authContext.devTelegramId
      ? String(authContext.devTelegramId)
      : null;

  apiAuthContext = {
    initData,
    devTelegramId: initData.trim().length > 0 ? null : devTelegramId,
  };

  console.info("[WebApp API] client initialized", {
    telegram_auth_header_ready: apiAuthContext.initData.trim().length > 0,
    init_data_present: apiAuthContext.initData.trim().length > 0,
    init_data_length: apiAuthContext.initData.length,
    dev_auth_ready: Boolean(apiAuthContext.devTelegramId),
  });
}

function getConfiguredAuthHeaders() {
  if (apiAuthContext.initData.trim().length > 0) {
    return { [TELEGRAM_INIT_DATA_HEADER]: apiAuthContext.initData };
  }
  if (apiAuthContext.devTelegramId) {
    return { [DEV_TELEGRAM_ID_HEADER]: apiAuthContext.devTelegramId };
  }
  return {};
}

function getConfiguredAuthQueryParams() {
  if (apiAuthContext.initData.trim().length > 0) {
    return new URLSearchParams({ init_data: apiAuthContext.initData });
  }
  if (apiAuthContext.devTelegramId) {
    return new URLSearchParams({ telegram_id: apiAuthContext.devTelegramId });
  }
  return new URLSearchParams();
}

function withConfiguredAuthQuery(url) {
  const full = new URL(url, window.location.origin);
  const authParams = getConfiguredAuthQueryParams();
  authParams.forEach((value, key) => {
    full.searchParams.set(key, value);
  });
  return full.toString();
}

async function request(path, options = {}) {
  const authHeaders = getConfiguredAuthHeaders();
  const headers = {
    ...(options.headers || {}),
    ...authHeaders,
  };
  const authHeaderAttached = Boolean(headers[TELEGRAM_INIT_DATA_HEADER] || headers[DEV_TELEGRAM_ID_HEADER]);

  console.info("[WebApp API] request", {
    request_path: `${API_BASE}${path}`,
    auth_header_attached: authHeaderAttached,
    telegram_init_data_header_attached: Boolean(headers[TELEGRAM_INIT_DATA_HEADER]),
  });

  if (!authHeaderAttached) {
    console.warn("[WebApp API] request blocked before fetch: auth header missing", {
      request_path: `${API_BASE}${path}`,
      auth_header_attached: false,
    });
    throw new ApiError(MISSING_TELEGRAM_DATA_MESSAGE, {
      status: 401,
      detail: MISSING_TELEGRAM_DATA_MESSAGE,
    });
  }

  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (!response.ok) {
    let message = "Request failed";
    let detail = "";
    try {
      const payload = await response.json();
      if (payload && payload.detail) {
        detail = String(payload.detail);
        message = detail;
      }
    } catch (_error) {
      message = response.statusText || message;
    }
    throw new ApiError(message, {
      status: response.status,
      detail,
    });
  }

  return response.json();
}

export const api = {
  async getTemplates() {
    return request("/templates");
  },

  async generateFromTemplate({ templateSlug, file }) {
    const form = new FormData();
    form.append("template_slug", templateSlug);
    form.append("photo", file);
    return request("/webapp/generate-from-template", {
      method: "POST",
      body: form,
    });
  },

  async getHistory(limit = 40) {
    return request(`/me/history?limit=${limit}`);
  },

  async getGeneration(generationId) {
    return request(`/me/generations/${generationId}`);
  },

  async getBalance() {
    return request("/me/balance");
  },

  async getProfile() {
    return request("/me/profile");
  },

  async getExtendedProfile() {
    return request("/me/profile/extended");
  },

  async getProducts() {
    return request("/billing/packages");
  },

  async createPayment({ packageSlug, provider }) {
    return request("/billing/payments/create", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        package_slug: packageSlug,
        provider,
      }),
    });
  },

  async getPaymentStatus(paymentId, syncProvider = true) {
    return request(`/billing/payments/${paymentId}/status?sync_provider=${syncProvider ? "true" : "false"}`);
  },

  async cancelPayment(paymentId) {
    return request(`/billing/payments/${paymentId}/cancel`, {
      method: "POST",
    });
  },

  async getTransactions(limit = 12) {
    return request(`/me/transactions?limit=${limit}`);
  },

  async getPayments(limit = 12) {
    return request(`/me/payments?limit=${limit}`);
  },

  withAuthQuery(url) {
    return withConfiguredAuthQuery(url);
  },

  async downloadImage(url, filename = "generation.png") {
    const headers = getConfiguredAuthHeaders();
    const authHeaderAttached = Boolean(headers[TELEGRAM_INIT_DATA_HEADER] || headers[DEV_TELEGRAM_ID_HEADER]);
    console.info("[WebApp API] request", {
      request_path: new URL(url, window.location.origin).pathname,
      auth_header_attached: authHeaderAttached,
      telegram_init_data_header_attached: Boolean(headers[TELEGRAM_INIT_DATA_HEADER]),
    });
    if (!authHeaderAttached) {
      console.warn("[WebApp API] request blocked before fetch: auth header missing", {
        request_path: new URL(url, window.location.origin).pathname,
        auth_header_attached: false,
      });
      throw new ApiError(MISSING_TELEGRAM_DATA_MESSAGE, {
        status: 401,
        detail: MISSING_TELEGRAM_DATA_MESSAGE,
      });
    }
    const response = await fetch(withConfiguredAuthQuery(url), { headers });
    if (!response.ok) {
      throw new Error("Failed to download image");
    }

    const blob = await response.blob();
    const objectUrl = window.URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = filename;
    anchor.click();
    window.URL.revokeObjectURL(objectUrl);
  },
};
