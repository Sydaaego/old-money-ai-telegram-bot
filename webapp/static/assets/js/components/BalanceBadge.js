import { html } from "../lib.js";

export function BalanceBadge({ balance, onOpenProfile }) {
  const safeBalance = Number.isFinite(balance) ? balance : "--";

  return html`
    <button className="balance-badge" onClick=${onOpenProfile}>
      <span className="balance-badge__label">Баланс</span>
      <span className="balance-badge__value">${safeBalance}</span>
      <span className="balance-badge__suffix">доступно генераций</span>
    </button>
  `;
}
