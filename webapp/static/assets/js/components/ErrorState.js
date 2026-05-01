import { html } from "../lib.js";

export function ErrorState({ title = "Не удалось загрузить данные", description, actionLabel, onAction }) {
  return html`
    <div className="state-card error-state">
      <h3>${title}</h3>
      <p>${description || "Попробуй обновить экран."}</p>
      ${actionLabel && onAction ? html`<button className="btn btn-primary" onClick=${onAction}>${actionLabel}</button>` : null}
    </div>
  `;
}
