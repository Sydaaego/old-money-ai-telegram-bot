import { html } from "../lib.js";

function formatDate(value) {
  if (!value) {
    return "";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  return new Intl.DateTimeFormat("ru-RU", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

function modeLabel(mode) {
  if (mode === "edit") {
    return "Редактирование";
  }
  if (mode === "prompt") {
    return "Свой стиль";
  }
  return "Генерация";
}

function statusLabel(status) {
  if (status === "completed") {
    return "Готово";
  }
  if (status === "failed") {
    return "Ошибка";
  }
  if (status === "processing") {
    return "В очереди";
  }
  if (status === "pending") {
    return "В очереди";
  }
  return "Ожидание";
}

export function HistoryGrid({ items, onSelectItem, onDownloadItem, onEditItem }) {
  return html`
    <div className="history-grid">
      ${items.map(
        (item) => html`
          <article className="history-card" key=${item.id}>
            <button className="history-card__tap" onClick=${() => onSelectItem(item)}>
              <div className="history-card__image-wrap">
                ${item.result_image_url
                  ? html`<img src=${item.result_image_url} alt=${`Generation ${item.id}`} loading="lazy" />`
                  : html`<div className="history-card__placeholder">${statusLabel(item.status)}</div>`}
              </div>
              <div className="history-card__meta">
                <span className="history-card__title">${item.template_title || modeLabel(item.mode)}</span>
                <span className="history-card__date">${formatDate(item.created_at)}</span>
                <span className=${`history-status history-status--${item.status}`}>${statusLabel(item.status)}</span>
              </div>
            </button>
            ${item.status === "completed" && item.result_image_url
              ? html`
                  <div className="history-card__actions">
                    <button className="btn btn-ghost history-card__action" onClick=${() => onSelectItem(item)}>Открыть</button>
                    <button className="btn btn-secondary history-card__action" onClick=${() => onDownloadItem(item)}>
                      Скачать
                    </button>
                    <button className="btn btn-primary history-card__action" onClick=${() => onEditItem(item)}>
                      Править
                    </button>
                  </div>
                `
              : null}
          </article>
        `,
      )}
    </div>
  `;
}
