import { html } from "../lib.js";

export function EmptyState({ title, description, actionLabel, onAction }) {
  return html`
    <div className="state-card empty-state">
      <h3>${title}</h3>
      <p>${description}</p>
      ${actionLabel && onAction ? html`<button className="btn btn-secondary" onClick=${onAction}>${actionLabel}</button>` : null}
    </div>
  `;
}
