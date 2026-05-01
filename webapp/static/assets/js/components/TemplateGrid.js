import { html } from "../lib.js";
import { TemplateCard } from "./TemplateCard.js";

export function TemplateGrid({ templates, onSelect }) {
  return html`
    <section className="template-gallery">
      <div className="template-gallery__heading">
        <h2>Underground AI photo atelier</h2>
        <p>Выбери визуальный режим, загрузи фото и отправь его в цифровую фотолабораторию.</p>
      </div>
      <div className="template-grid">
        ${templates.map((item) => html`<${TemplateCard} key=${item.slug} template=${item} onSelect=${onSelect} />`)}
      </div>
    </section>
  `;
}
