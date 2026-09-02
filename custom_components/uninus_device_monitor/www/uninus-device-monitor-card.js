class UNiNUSDeviceMonitorCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
  }

  static getStubConfig() {
    return { entity_ids: [], default_view: "A" };
  }

  setConfig(config) {
    if (!config || typeof config !== "object") {
      throw new Error("Card configuration is required");
    }
    const ids = config.entity_ids ?? [];
    if (!Array.isArray(ids) || ids.some((id) => typeof id !== "string")) {
      throw new Error("entity_ids must be an array of entity IDs");
    }
    const defaultView = String(config.default_view ?? "A").toUpperCase();
    if (!["A", "B", "C"].includes(defaultView)) {
      throw new Error("default_view must be A, B, or C");
    }
    this._config = { ...config, entity_ids: [...ids], default_view: defaultView };
    this._view = defaultView;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    return Math.max(3, (this._config?.entity_ids?.length ?? 0) + 2);
  }

  _escape(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  _devices() {
    return (this._config?.entity_ids ?? []).map((entityId) => {
      const entity = this._hass?.states?.[entityId];
      return {
        entityId,
        name: entity?.attributes?.friendly_name ?? entityId,
        state: entity?.state ?? "not_found",
        lastUpdated: entity?.last_updated ?? "—",
      };
    });
  }

  _content(devices) {
    if (this._view === "A") {
      if (!devices.length) {
        return '<p class="empty">尚未設定 Entity。請在卡片 YAML 加入 entity_ids。</p>';
      }
      return `<div class="grid">${devices.map((device) => `
        <article class="device">
          <strong>${this._escape(device.name)}</strong>
          <span>${this._escape(device.entityId)}</span>
          <b data-state="${this._escape(device.state)}">${this._escape(device.state)}</b>
        </article>`).join("")}</div>`;
    }
    if (this._view === "B") {
      return `<div class="diagnostics">
        <p>已設定 <strong>${devices.length}</strong> 個 Entity；此檢視只呈現目前 HA state，不建立告警。</p>
        ${devices.map((device) => `<p><code>${this._escape(device.entityId)}</code><br><small>last_updated: ${this._escape(device.lastUpdated)}</small></p>`).join("")}
      </div>`;
    }
    return `<div class="foundation">
      <h3>Foundation / Vertical Slice</h3>
      <p><code>entity_ids</code>：${devices.length} 個；<code>default_view</code>：${this._escape(this._config.default_view)}</p>
      <p class="notice">持久告警、確認／解除與歷史時間軸尚未實作；請勿把本頁當作正式告警系統。</p>
    </div>`;
  }

  _render() {
    if (!this._config) return;
    const devices = this._devices();
    this.shadowRoot.innerHTML = `
      <style>
        uninus-device-monitor-card { display: block; }
        .shell { color: var(--primary-text-color); background: var(--ha-card-background, var(--card-background-color)); border-radius: var(--ha-card-border-radius, 12px); box-shadow: var(--ha-card-box-shadow); overflow: hidden; }
        header { padding: 20px; background: linear-gradient(120deg, var(--primary-color), var(--accent-color)); color: var(--text-primary-color, white); }
        h2, h3, p { margin: 0; } header p { margin-top: 6px; opacity: .85; }
        nav { display: flex; gap: 8px; padding: 12px 16px; border-bottom: 1px solid var(--divider-color); }
        button { min-height: 40px; padding: 0 16px; border: 0; border-radius: 999px; cursor: pointer; color: var(--primary-text-color); background: var(--secondary-background-color); }
        button[aria-pressed="true"] { color: var(--text-primary-color, white); background: var(--primary-color); }
        main { padding: 16px; }
        .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 12px; }
        .device { display: grid; gap: 6px; padding: 14px; border: 1px solid var(--divider-color); border-radius: 10px; }
        .device span, small { color: var(--secondary-text-color); overflow-wrap: anywhere; }
        .device b { justify-self: start; padding: 3px 9px; border-radius: 999px; background: var(--secondary-background-color); }
        .diagnostics, .foundation { display: grid; gap: 12px; }
        .notice { padding: 12px; border-left: 4px solid var(--warning-color, #f6a623); background: color-mix(in srgb, var(--warning-color, #f6a623) 12%, transparent); }
        .empty { color: var(--secondary-text-color); }
      </style>
      <ha-card class="shell">
        <header><h2>UNiNUS Device Monitoring Center</h2><p>Phase 0 · 最小垂直切片</p></header>
        <nav aria-label="監控檢視">
          ${["A", "B", "C"].map((view) => `<button type="button" data-view="${view}" aria-pressed="${this._view === view}">${view}</button>`).join("")}
        </nav>
        <main>${this._content(devices)}</main>
      </ha-card>`;
    this.shadowRoot.querySelectorAll("button[data-view]").forEach((button) => {
      button.addEventListener("click", () => {
        this._view = button.dataset.view;
        this._render();
      });
    });
  }
}

if (!customElements.get("uninus-device-monitor-card")) {
  customElements.define("uninus-device-monitor-card", UNiNUSDeviceMonitorCard);
}

window.customCards = window.customCards || [];
window.customCards.push({
  type: "uninus-device-monitor-card",
  name: "UNiNUS Device Monitoring Center",
  description: "Foundation card shell with A/B/C views for configured devices.",
  preview: false,
});
