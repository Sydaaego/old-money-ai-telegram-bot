import { html } from "../lib.js";

export function UploadDropzone({ file, previewUrl, onSelectFile, onClear }) {
  const handleChange = (event) => {
    const target = event.target;
    const nextFile = target.files && target.files[0] ? target.files[0] : null;
    if (nextFile) {
      onSelectFile(nextFile);
    }
  };

  return html`
    <div className="upload-dropzone">
      <input
        id="template-upload-input"
        type="file"
        accept="image/*"
        onChange=${handleChange}
        className="upload-dropzone__input"
      />
      <label htmlFor="template-upload-input" className="upload-dropzone__label">
        ${previewUrl
          ? html`<img className="upload-dropzone__preview" src=${previewUrl} alt="preview" />`
          : html`<span className="upload-dropzone__placeholder">Загрузи фото</span>`}
      </label>

      <div className="upload-dropzone__meta">
        <span>${file ? file.name : "Файл не выбран"}</span>
        ${file ? html`<button className="btn btn-ghost" onClick=${onClear}>Очистить</button>` : null}
      </div>
    </div>
  `;
}
