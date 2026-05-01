import { html } from "../lib.js";

export function ResultViewer({ imageUrl, templateTitle, onDownload, onRegenerate, onEdit, onBackToTemplates }) {
  return html`
    <section className="result-viewer">
      <div className="result-viewer__image-wrap">
        <img src=${imageUrl} alt=${templateTitle || "Результат"} className="result-viewer__image" />
      </div>
      <div className="result-viewer__meta">
        <h2>${templateTitle || "Результат готов"}</h2>
      </div>
      <div className="result-viewer__actions">
        <button className="btn btn-primary" onClick=${onDownload}>Скачать</button>
        <button className="btn btn-secondary" onClick=${onRegenerate}>Сгенерировать снова</button>
        <button className="btn btn-secondary" onClick=${onEdit}>Править в Telegram</button>
        <button className="btn btn-ghost" onClick=${onBackToTemplates}>К шаблонам</button>
      </div>
      <p className="result-viewer__hint">Если скачивание на iPhone не сработает, скачай готовое фото из чата с ботом.</p>
    </section>
  `;
}
