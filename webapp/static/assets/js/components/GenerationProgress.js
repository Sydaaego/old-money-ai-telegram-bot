import { html } from "../lib.js";

const statusMap = {
  submitted: "В очереди",
  pending: "В очереди",
  processing: "Генерируем",
  completed: "Готово",
  failed: "Ошибка",
};

export function GenerationProgress({ status, generationId, onBack }) {
  const label = statusMap[status] || "Генерация...";
  return html`
    <section className="progress-card">
      <button className="btn btn-ghost progress-card__back" onClick=${onBack}>Назад к шаблону</button>
      <div className="progress-ring"></div>
      <h2>${label}</h2>
      <p>Заявка #${generationId}</p>
      <div className="progress-steps">
        <div className=${`progress-step ${status === "pending" || status === "submitted" ? "active" : ""}`}>В очереди</div>
        <div className=${`progress-step ${status === "processing" ? "active" : ""}`}>Генерируем</div>
        <div className=${`progress-step ${status === "completed" ? "active" : ""}`}>Почти готово</div>
      </div>
    </section>
  `;
}
