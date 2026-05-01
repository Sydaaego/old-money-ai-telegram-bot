import { React, html } from "../lib.js";

export function TemplateCard({ template, onSelect }) {
  const [imageFailed, setImageFailed] = React.useState(false);
  const previewUrl = String(template.preview_url || "").trim();
  const hasPreview = previewUrl.length > 0 && !imageFailed;

  return html`
    <button className="template-card" onClick=${() => onSelect(template)}>
      <div className="template-card__image-wrap">
        ${hasPreview
          ? html`
              <img
                className="template-card__image"
                src=${previewUrl}
                alt=${template.title}
                loading="lazy"
                decoding="async"
                onError=${() => setImageFailed(true)}
              />
            `
          : html`<div className="template-card__image-fallback">${template.title}</div>`}
        <div className="template-card__overlay"></div>
        <span className="template-card__badge">${template.category || "Стиль"}</span>
      </div>
      <div className="template-card__meta">
        <h3>${template.title}</h3>
        <p>${template.description}</p>
        <span className="template-card__cta">Открыть режим</span>
      </div>
    </button>
  `;
}
