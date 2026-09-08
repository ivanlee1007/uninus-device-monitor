const CARD_VERSION = "0.4.0";
const INVENTORY_COMMAND = "uninus_device_monitor/inventory";
const VIEW_ALIASES = Object.freeze({ A: "A", B: "B", C: "C", MATRIX: "A", ZONE: "B", COMMAND: "C" });
const VIEWS = Object.freeze([
  { id: "A", label: "色彩矩陣", hint: "Matrix" },
  { id: "B", label: "區域泳道", hint: "Zone" },
  { id: "C", label: "告警指揮台", hint: "Command" },
]);
const STATUS_ORDER = Object.freeze({ unavailable: 0, degraded: 1, unknown: 2, disabled: 3, healthy: 4 });
const SAFE_ATTRIBUTE_NAMES = new Set(["friendly_name", "device_class", "state_class", "unit_of_measurement", "icon"]);
const STATUS_META = Object.freeze({
  healthy: { label: "健康", shape: "●", detail: "可用" },
  unavailable: { label: "無法使用", shape: "◆", detail: "異常" },
  degraded: { label: "降級", shape: "▲", detail: "警告" },
  unknown: { label: "未知", shape: "?", detail: "狀態不明" },
  disabled: { label: "已停用", shape: "■", detail: "未監控" },
});

class UNiNUSDeviceMonitorCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._snapshot = null;
    this._loading = false;
    this._error = null;
    this._source = "inventory";
    this._search = "";
    this._statusFilter = "all";
    this._sortOrder = "name";
    this._generation = 0;
    this._refreshTimer = null;
    this._refreshNeeded = false;
    this._activeGeneration = null;
    this._compact = false;
    this._selectedDeviceId = null;
    this._originatingDeviceButton = null;
    this._detailNotice = null;
    this._suppressedDialogCloses = new WeakSet();
    this._renderedMarkup = null;
    this._renderedDialogContent = null;
  }

  static getStubConfig() {
    return { default_view: "A", allow_view_switch: true };
  }

  setConfig(config) {
    if (!config || typeof config !== "object" || Array.isArray(config)) {
      throw new Error("Card configuration is required");
    }
    const arrays = ["entity_ids", "device_ids", "area_ids", "label_ids"];
    const normalized = {};
    for (const field of arrays) {
      const value = config[field] ?? [];
      if (!Array.isArray(value) || value.some((item) => typeof item !== "string")) {
        throw new Error(`${field} must be an array of IDs`);
      }
      normalized[field] = [...value];
    }
    const viewKey = String(config.default_view ?? "A").trim().toUpperCase();
    const defaultView = VIEW_ALIASES[viewKey];
    if (!defaultView) {
      throw new Error("default_view must be A/B/C or matrix/zone/command");
    }
    if (config.allow_view_switch !== undefined && typeof config.allow_view_switch !== "boolean") {
      throw new Error("allow_view_switch must be a boolean");
    }
    const refreshDebounce = config.refresh_debounce ?? 150;
    if (typeof refreshDebounce !== "number" || !Number.isFinite(refreshDebounce) || refreshDebounce < 0 || refreshDebounce > 5000) {
      throw new Error("refresh_debounce must be a finite number from 0 through 5000 milliseconds");
    }
    const previousScope = this._config ? this._scopeKey(this._config) : null;
    this._config = {
      ...config,
      ...normalized,
      default_view: defaultView,
      allow_view_switch: config.allow_view_switch !== false,
      refresh_debounce: refreshDebounce,
    };
    if (previousScope !== null && previousScope !== this._scopeKey(this._config)) {
      this._dismissDeviceDetail("Selected device is no longer available.");
      this._snapshot = null;
      this._source = "inventory";
      this._error = null;
    }
    this._storageKey = `uninus-device-monitor:view:${String(config.storage_key ?? "default")}`;
    const saved = this._config.allow_view_switch ? this._readSavedView() : null;
    this._view = saved ?? defaultView;
    this._render();
    if (this._hass) this._queueRefresh(true);
  }

  _scopeKey(config) {
    return JSON.stringify(["device_ids", "area_ids", "label_ids", "entity_ids"]
      .map((field) => [...config[field]].sort()));
  }

  set hass(hass) {
    const first = !this._hass;
    const statesChanged = this._hass?.states !== hass?.states;
    this._hass = hass;
    if (!this._config) return;
    if (first) this._queueRefresh(true);
    else if (statesChanged) this._queueRefresh(false);
    else if (!this._snapshot && !this._loading) this._queueRefresh(true);
  }

  connectedCallback() {
    if (typeof ResizeObserver === "function" && !this._resizeObserver) {
      this._resizeObserver = new ResizeObserver((entries) => {
        const width = entries?.[0]?.contentRect?.width ?? this.getBoundingClientRect?.().width ?? 0;
        const compact = width > 0 && width < 560;
        if (compact !== this._compact) {
          this._compact = compact;
          this._render();
        }
      });
      this._resizeObserver.observe(this);
    }
    const missingSnapshot = !this._snapshot && this._activeGeneration === null && this._refreshTimer === null;
    if (this._config && this._hass && (this._refreshNeeded || missingSnapshot)) this._queueRefresh(true);
  }

  disconnectedCallback() {
    this._dismissDeviceDetail();
    if (this._refreshTimer !== null || this._activeGeneration !== null) this._refreshNeeded = true;
    clearTimeout(this._refreshTimer);
    this._refreshTimer = null;
    this._generation += 1;
    this._activeGeneration = null;
    this._resizeObserver?.disconnect();
    this._resizeObserver = null;
  }

  getCardSize() {
    const count = this._snapshot?.devices?.length ?? this._config?.entity_ids?.length ?? 0;
    return Math.max(4, Math.min(12, Math.ceil(count / 3) + 3));
  }

  _readSavedView() {
    try {
      const saved = window.localStorage?.getItem(this._storageKey);
      return VIEW_ALIASES[String(saved ?? "").toUpperCase()] ?? null;
    } catch (_error) {
      return null;
    }
  }

  _saveView(view) {
    try { window.localStorage?.setItem(this._storageKey, view); } catch (_error) { /* storage is optional */ }
  }

  _queueRefresh(immediate) {
    clearTimeout(this._refreshTimer);
    this._refreshTimer = null;
    this._refreshNeeded = false;
    const generation = ++this._generation;
    if (!this._snapshot) this._loading = true;
    this._render();
    if (immediate) {
      this._loadInventory(generation);
      return;
    }
    this._refreshTimer = setTimeout(() => {
      this._refreshTimer = null;
      this._loadInventory(generation);
    }, this._config.refresh_debounce);
  }

  async _loadInventory(generation) {
    this._activeGeneration = generation;
    this._loading = !this._snapshot;
    this._error = null;
    this._render();
    try {
      if (typeof this._hass?.callWS !== "function") throw new Error("hass.callWS is unavailable");
      const payload = { type: INVENTORY_COMMAND };
      for (const field of ["device_ids", "area_ids", "label_ids"]) {
        if (this._config[field].length) payload[field] = [...this._config[field]];
      }
      const snapshot = await this._hass.callWS(payload);
      if (generation !== this._generation) return;
      this._validateSnapshot(snapshot);
      if (this._selectedDeviceId !== null && !snapshot.devices.some((device) => device.device_id === this._selectedDeviceId)) {
        this._dismissDeviceDetail("Selected device is no longer available.");
      } else {
        this._detailNotice = null;
      }
      this._snapshot = snapshot;
      this._source = "inventory";
    } catch (error) {
      if (generation !== this._generation) return;
      if (this._selectedDeviceId !== null) {
        this._dismissDeviceDetail("Selected device is no longer available.");
      }
      this._error = error instanceof Error ? error.message : String(error);
      if (this._config.entity_ids.length) {
        this._snapshot = this._legacySnapshot();
        this._source = "legacy";
      } else {
        this._snapshot = null;
      }
    } finally {
      if (this._activeGeneration === generation) this._activeGeneration = null;
      if (generation === this._generation) {
        this._loading = false;
        this._render();
      }
    }
  }

  _validateSnapshot(snapshot) {
    const isRecord = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
    const isText = (value) => typeof value === "string" && value.length > 0;
    const isOptionalText = (value) => value === null || isText(value);
    const isSafeScalar = (value) => value === null || (typeof value === "string" && value.length <= 256) || typeof value === "boolean"
      || (typeof value === "number" && Number.isFinite(value));
    const isArea = (value) => value === null || (isRecord(value) && isText(value.area_id) && isText(value.name));
    const levels = ["healthy", "degraded", "unavailable", "unknown", "disabled"];
    const isReason = (value, deviceReason) => isRecord(value)
      && (!deviceReason || value.entity_id === null || isText(value.entity_id))
      && isText(value.code)
      && isText(value.rule_id)
      && (!Object.hasOwn(value, "provenance") || value.provenance === null || isText(value.provenance));
    const isHealth = (value, deviceHealth = false) => isRecord(value)
      && levels.includes(value.level)
      && Array.isArray(value.reasons)
      && value.reasons.every((reason) => isReason(reason, deviceHealth));
    const isProjection = (value, attributeCount) => isRecord(value)
      && Number.isInteger(value.safe_attribute_count)
      && value.safe_attribute_count === attributeCount
      && typeof value.attributes_omitted === "boolean";
    const isSafeAttributes = (value) => isRecord(value)
      && Object.entries(value).every(([key, item]) => SAFE_ATTRIBUTE_NAMES.has(key) && isSafeScalar(item));
    const isEntity = (value) => isRecord(value)
      && isText(value.entity_id)
      && isText(value.name)
      && isText(value.domain)
      && isOptionalText(value.platform)
      && (value.state === null || (typeof value.state === "string" && value.state.length <= 1024))
      && isSafeScalar(value.unit_of_measurement)
      && isOptionalText(value.last_changed)
      && isOptionalText(value.last_updated)
      && isSafeAttributes(value.safe_attributes)
      && isProjection(value.projection, Object.keys(value.safe_attributes).length)
      && ["available", "unavailable", "missing", "disabled"].includes(value.availability)
      && typeof value.disabled === "boolean"
      && isArea(value.area)
      && isHealth(value.health);
    const isDevice = (value) => isRecord(value)
      && isText(value.device_id)
      && isText(value.name)
      && isOptionalText(value.manufacturer)
      && isOptionalText(value.model)
      && isOptionalText(value.sw_version)
      && isOptionalText(value.hw_version)
      && isArea(value.area)
      && Array.isArray(value.integration_domains)
      && value.integration_domains.every(isText)
      && typeof value.disabled === "boolean"
      && Array.isArray(value.entities)
      && value.entities.every(isEntity)
      && isHealth(value.health, true);
    if (!isRecord(snapshot)
      || snapshot.schema_version !== 2
      || !Array.isArray(snapshot.devices)
      || !snapshot.devices.every(isDevice)
      || !Array.isArray(snapshot.orphan_entities)
      || !snapshot.orphan_entities.every(isEntity)
      || !Array.isArray(snapshot.areas)
      || !snapshot.areas.every((area) => area !== null && isArea(area))) {
      throw new Error("Unsupported inventory snapshot schema");
    }
  }

  _legacySnapshot() {
    const devices = this._config.entity_ids.map((entityId) => {
      const state = this._hass?.states?.[entityId];
      return {
        device_id: `legacy:${entityId}`,
        name: state?.attributes?.friendly_name ?? entityId,
        area: null,
        entities: [{
          entity_id: entityId,
          name: state?.attributes?.friendly_name ?? entityId,
          state: state?.state ?? null,
          availability: state ? (String(state.state).toLowerCase() === "unavailable" ? "unavailable" : String(state.state).toLowerCase() === "unknown" ? "unavailable" : "available") : "missing",
          disabled: false,
        }],
      };
    });
    return {
      schema_version: 1,
      devices,
      orphan_entities: [],
      areas: [],
      counts: { devices: devices.length, entities: devices.length, orphan_entities: 0 },
    };
  }

  _deviceStatus(device) {
    if (this._snapshot?.schema_version === 2) return device.health.level;
    const entities = Array.isArray(device.entities) ? device.entities : [];
    if (!entities.length) return "unknown";
    if (entities.some((entity) => String(entity.state ?? "").toLowerCase() === "unavailable")) return "unavailable";
    if (entities.some((entity) => String(entity.state ?? "").toLowerCase() === "unknown" || entity.availability === "missing")) return "unknown";
    if (device.disabled || entities.every((entity) => entity.disabled || entity.availability === "disabled")) return "disabled";
    if (entities.some((entity) => entity.availability === "unavailable")) return "unavailable";
    return "healthy";
  }

  _devices() {
    const devices = (this._snapshot?.devices ?? []).map((device) => ({
      ...device,
      _status: this._deviceStatus(device),
      _areaName: device.area?.name ?? "未分區",
    }));
    const query = this._search.trim().toLocaleLowerCase();
    const visible = devices.filter((device) => {
      const haystack = [device.name, device.device_id, device._areaName, ...(device.entities ?? []).flatMap((entity) => [entity.name, entity.entity_id])]
        .join(" ").toLocaleLowerCase();
      return (!query || haystack.includes(query)) && (this._statusFilter === "all" || device._status === this._statusFilter);
    });
    return visible.sort((left, right) => {
      if (this._sortOrder === "status") return STATUS_ORDER[left._status] - STATUS_ORDER[right._status] || this._compareName(left, right);
      if (this._sortOrder === "area") return left._areaName.localeCompare(right._areaName) || this._compareName(left, right);
      return this._compareName(left, right);
    });
  }

  _compareName(left, right) {
    return String(left.name ?? left.device_id).localeCompare(String(right.name ?? right.device_id));
  }

  _summary(devices) {
    const count = (status) => devices.filter((device) => device._status === status).length;
    return `<section class="summary" aria-label="設備健康摘要">
      <span><b>${devices.length}</b> 設備</span>
      <span class="healthy"><b>${count("healthy")}</b> 健康</span>
      <span class="unavailable"><b>${count("unavailable")}</b> 無法使用</span>
      <span class="degraded"><b>${count("degraded")}</b> 降級</span>
      <span class="unknown"><b>${count("unknown")}</b> 未知</span>
      <span class="disabled"><b>${count("disabled")}</b> 已停用</span>
    </section>`;
  }

  _status(device) {
    const meta = STATUS_META[device._status];
    return `<span class="status status-${device._status}" aria-label="狀態：${meta.label}"><i class="status-shape" aria-hidden="true">${meta.shape}</i>${meta.label}</span>`;
  }

  _entityList(device) {
    return `<ul class="entities">${(device.entities ?? []).map((entity) => `<li><code>${this._escape(entity.entity_id)}</code><span>${this._escape(entity.state ?? "unknown")}</span></li>`).join("")}</ul>`;
  }

  _deviceTile(device, detailed = false) {
    const deviceId = this._escape(device.device_id);
    const label = this._escape(`開啟 ${device.name ?? device.device_id} (${device.device_id}) 設備詳細資料`);
    return `<article class="device-frame"><button type="button" class="device status-border-${device._status}" data-status="${device._status}" data-device-id="${deviceId}" aria-label="${label}">
      <div class="device-title"><strong>${this._escape(device.name ?? device.device_id)}</strong>${this._status(device)}</div>
      <small>${this._escape(device._areaName)} · ${this._escape(device.device_id)}</small>
      ${detailed ? this._entityList(device) : `<span class="entity-count">${device.entities?.length ?? 0} Entities</span>`}
    </button></article>`;
  }

  _findDevice(deviceId) {
    return (this._snapshot?.devices ?? []).find((device) => device.device_id === deviceId) ?? null;
  }

  _findDeviceButton(deviceId) {
    return [...this.shadowRoot.querySelectorAll("button[data-device-id]")]
      .find((button) => button.dataset.deviceId === deviceId) ?? null;
  }

  _display(value, missing = "Not provided") {
    return value === null || value === undefined ? missing : this._escape(value);
  }

  _healthReasons(health, deviceLevel = false) {
    if (!health.reasons.length) return '<p class="empty-detail">No health reasons reported.</p>';
    const reasons = [...health.reasons].sort((left, right) => {
      const leftKey = [left.entity_id ?? "", left.code, left.rule_id, left.provenance ?? ""].join("\u0000");
      const rightKey = [right.entity_id ?? "", right.code, right.rule_id, right.provenance ?? ""].join("\u0000");
      return leftKey.localeCompare(rightKey);
    });
    return `<ul class="reason-list">${reasons.map((reason) => `<li>${deviceLevel ? `<span><strong>Entity</strong> ${this._display(reason.entity_id, "Not applicable")}</span>` : ""}<span><strong>Code</strong> ${this._escape(reason.code)}</span><span><strong>Rule</strong> ${this._escape(reason.rule_id)}</span>${Object.hasOwn(reason, "provenance") ? `<span><strong>Provenance</strong> ${this._display(reason.provenance)}</span>` : ""}</li>`).join("")}</ul>`;
  }

  _entityDetail(entity) {
    const attributes = Object.entries(entity.safe_attributes)
      .filter(([key]) => SAFE_ATTRIBUTE_NAMES.has(key))
      .sort(([left], [right]) => left.localeCompare(right));
    const state = entity.state === null ? "Unavailable" : this._escape(entity.state);
    const unit = entity.unit_of_measurement === null ? "Not provided" : this._escape(entity.unit_of_measurement);
    return `<article class="entity-detail">
      <h4>${this._escape(entity.name)}</h4>
      <code>${this._escape(entity.entity_id)}</code>
      <dl class="detail-grid">
        <div><dt>Domain</dt><dd>${this._escape(entity.domain)}</dd></div><div><dt>Platform</dt><dd>${this._display(entity.platform)}</dd></div>
        <div><dt>State</dt><dd>${state}${entity.state === null ? "" : ` ${unit}`}</dd></div><div><dt>Unit</dt><dd>${unit}</dd></div>
        <div><dt>Availability</dt><dd>${this._escape(entity.availability)}</dd></div><div><dt>Disabled</dt><dd>${entity.disabled ? "Yes" : "No"}</dd></div>
        <div><dt>Last changed</dt><dd>${this._display(entity.last_changed, "Unavailable")}</dd></div><div><dt>Last updated</dt><dd>${this._display(entity.last_updated, "Unavailable")}</dd></div>
        <div><dt>Health</dt><dd>${this._escape(entity.health.level)}</dd></div>
      </dl>
      <section class="health-detail"><h5>Entity health reasons</h5>${this._healthReasons(entity.health)}</section>
      <section class="attribute-detail"><h5>Safe attributes</h5>${attributes.length ? `<dl>${attributes.map(([key, value]) => `<div><dt>${this._escape(key)}</dt><dd>${this._escape(value === null ? "null" : value)}</dd></div>`).join("")}</dl>` : '<p class="empty-detail">No safe attributes.</p>'}${entity.projection.attributes_omitted ? '<p class="projection-note">Some attributes omitted by safe projection.</p>' : ""}</section>
    </article>`;
  }

  _dialogContent(device) {
    const integrations = [...device.integration_domains].sort((left, right) => left.localeCompare(right));
    const entities = [...device.entities].sort((left, right) => left.entity_id.localeCompare(right.entity_id));
    return `<section class="dialog-content" aria-labelledby="device-detail-title">
      <div class="dialog-heading"><div><p class="eyebrow">設備詳細資料</p><h2 id="device-detail-title">${this._escape(device.name)}</h2></div><button id="close-device-detail" type="button" aria-label="關閉設備詳細資料">關閉</button></div>
      <dl class="detail-grid device-metadata">
        <div><dt>Device ID</dt><dd><code>${this._escape(device.device_id)}</code></dd></div>
        <div><dt>Area</dt><dd>${device.area ? `${this._escape(device.area.name)} <code>${this._escape(device.area.area_id)}</code>` : "Unavailable"}</dd></div>
        <div><dt>Manufacturer</dt><dd>${this._display(device.manufacturer)}</dd></div><div><dt>Model</dt><dd>${this._display(device.model)}</dd></div>
        <div><dt>Hardware</dt><dd>${this._display(device.hw_version)}</dd></div><div><dt>Software</dt><dd>${this._display(device.sw_version)}</dd></div>
        <div><dt>Disabled</dt><dd>${device.disabled ? "Yes" : "No"}</dd></div>
        <div><dt>Integration sources</dt><dd>${integrations.length ? integrations.map((domain) => `<code>${this._escape(domain)}</code>`).join(" ") : "Not provided"}</dd></div>
      </dl>
      <section class="health-detail"><h3>Device health: <span>${this._escape(device.health.level)}</span></h3>${this._healthReasons(device.health, true)}</section>
      <section class="entity-section"><h3>Entities (${entities.length})</h3>${entities.length ? `<div class="entity-list">${entities.map((entity) => this._entityDetail(entity)).join("")}</div>` : '<p class="empty-detail">No related entities.</p>'}</section>
    </section>`;
  }

  _installDialogHandlers(dialog) {
    dialog.querySelector?.("#close-device-detail")?.addEventListener("click", () => dialog.close());
  }

  _openDevice(deviceId, origin) {
    const device = this._findDevice(deviceId);
    const dialog = this.shadowRoot.querySelector("#device-detail");
    if (!device || !dialog) return;
    this._selectedDeviceId = device.device_id;
    this._originatingDeviceButton = origin;
    this._detailNotice = null;
    const content = this._dialogContent(device);
    dialog.innerHTML = content;
    this._renderedDialogContent = content;
    this._installDialogHandlers(dialog);
    if (!dialog.open) dialog.showModal();
  }

  _handleDialogClosed(dialog) {
    if (this.shadowRoot?.querySelector("#device-detail") !== dialog) return;
    if (this._suppressedDialogCloses.delete(dialog)) return;
    if (dialog.open) return;
    const origin = this._originatingDeviceButton;
    const deviceId = this._selectedDeviceId;
    this._selectedDeviceId = null;
    this._originatingDeviceButton = null;
    this._renderedDialogContent = null;
    if (origin?.focus && origin.isConnected && origin.dataset?.deviceId === deviceId) origin.focus();
    else this._findDeviceButton(deviceId)?.focus();
  }

  _dismissDeviceDetail(notice = null) {
    this._selectedDeviceId = null;
    this._originatingDeviceButton = null;
    this._renderedDialogContent = null;
    this._detailNotice = notice;
    const dialog = this.shadowRoot?.querySelector("#device-detail");
    if (!dialog) return;
    if (dialog.open) {
      this._suppressedDialogCloses.add(dialog);
      try {
        dialog.close();
      } catch (error) {
        this._suppressedDialogCloses.delete(dialog);
        throw error;
      } finally {
        dialog.innerHTML = "";
      }
    } else {
      dialog.innerHTML = "";
    }
  }

  _matrix(devices) {
    return `<section aria-labelledby="view-title"><h3 id="view-title">A · 色彩矩陣</h3><div class="matrix">${devices.map((device) => this._deviceTile(device)).join("")}</div></section>`;
  }

  _zones(devices) {
    const groups = new Map();
    for (const device of devices) {
      const key = device.area?.area_id ?? "__unassigned__";
      if (!groups.has(key)) groups.set(key, { name: device._areaName, devices: [] });
      groups.get(key).devices.push(device);
    }
    const lanes = [...groups.values()].sort((a, b) => a.name.localeCompare(b.name)).map((group) => `<section class="lane"><h4>${this._escape(group.name)} <span>${group.devices.length}</span></h4><div class="lane-devices">${group.devices.map((device) => this._deviceTile(device)).join("")}</div></section>`).join("");
    return `<section aria-labelledby="view-title"><h3 id="view-title">B · 區域泳道</h3><div class="lanes">${lanes}</div></section>`;
  }

  _command(devices) {
    const prioritized = [...devices].sort((left, right) => STATUS_ORDER[left._status] - STATUS_ORDER[right._status] || this._compareName(left, right));
    const orphans = this._snapshot?.orphan_entities ?? [];
    return `<section aria-labelledby="view-title"><h3 id="view-title">C · 告警指揮台</h3>
      <p class="scope-note">目前顯示即時健康異常；持久告警、確認與解除將於 M4 提供。</p>
      <div class="command-list">${prioritized.map((device) => this._deviceTile(device, true)).join("")}</div>
      ${orphans.length ? `<section class="orphans"><h4>未歸屬 Entity (${orphans.length})</h4><ul>${orphans.map((entity) => `<li><code>${this._escape(entity.entity_id)}</code> — 未知</li>`).join("")}</ul></section>` : ""}
    </section>`;
  }

  _content(devices) {
    if (this._loading) return '<div class="state-message" role="status"><span class="spinner" aria-hidden="true"></span>Loading / 載入設備快照…</div>';
    if (!this._snapshot) return `<div class="state-message error" role="alert"><strong>WebSocket error</strong><span>${this._escape(this._error ?? "Inventory unavailable")}</span><button id="retry-inventory" type="button">重試</button></div>`;
    if (!devices.length && !(this._view === "C" && this._snapshot.orphan_entities.length)) return '<div class="state-message" role="status">沒有符合條件的設備 / No matching devices</div>';
    if (this._view === "B") return this._zones(devices);
    if (this._view === "C") return this._command(devices);
    return this._matrix(devices);
  }

  _selectView(view, focus = false) {
    if (!VIEW_ALIASES[view] || (!this._config.allow_view_switch && view !== this._view)) return;
    this._view = view;
    this._saveView(view);
    this._render();
    if (focus) this.shadowRoot.querySelector(`button[data-view="${view}"]`)?.focus();
  }

  _onViewKeydown(event, current) {
    const index = VIEWS.findIndex((view) => view.id === current);
    let target = null;
    if (event.key === "ArrowRight" || event.key === "ArrowDown") target = VIEWS[(index + 1) % VIEWS.length].id;
    if (event.key === "ArrowLeft" || event.key === "ArrowUp") target = VIEWS[(index + VIEWS.length - 1) % VIEWS.length].id;
    if (event.key === "Home") target = "A";
    if (event.key === "End") target = "C";
    if (event.key === "Enter" || event.key === " ") target = current;
    if (target) {
      event.preventDefault();
      this._selectView(target, true);
    }
  }

  _escape(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  _captureRenderState() {
    const active = this.shadowRoot.activeElement ?? document.activeElement;
    let focus = null;
    if (active?.id) focus = { id: active.id };
    else if (active?.dataset?.view) focus = { view: active.dataset.view };
    else if (active?.dataset?.deviceId) focus = { deviceId: active.dataset.deviceId };
    if (focus && Number.isInteger(active.selectionStart) && Number.isInteger(active.selectionEnd)) {
      focus.selection = [active.selectionStart, active.selectionEnd, active.selectionDirection ?? "none"];
    }
    const dialog = this.shadowRoot.querySelector("#device-detail");
    return { focus, dialogScrollTop: dialog?.open ? dialog.scrollTop : null };
  }

  _restoreRenderState(state) {
    const dialog = this.shadowRoot.querySelector("#device-detail");
    if (dialog && state.dialogScrollTop !== null) dialog.scrollTop = state.dialogScrollTop;
    const focus = state.focus;
    if (!focus) return;
    let target = null;
    if (focus.id) target = this.shadowRoot.querySelector(`#${focus.id}`);
    else if (focus.view) target = this.shadowRoot.querySelector(`button[data-view="${focus.view}"]`);
    else if (focus.deviceId) target = this._findDeviceButton(focus.deviceId);
    target?.focus?.();
    if (target && focus.selection) target.setSelectionRange?.(...focus.selection);
  }

  _render() {
    if (!this._config) return;
    const currentDialog = this.shadowRoot.querySelector("#device-detail");
    if (this._selectedDeviceId !== null && currentDialog && !currentDialog.open) {
      this._handleDialogClosed(currentDialog);
    }
    const devices = this._devices();
    const showSummary = Boolean(this._snapshot) && !this._loading;
    const markup = `
      <style>
        :host { display:block; width:100%; min-width:0; contain:content; }
        * { box-sizing:border-box; }
        .shell { width:100%; min-width:0; color:var(--primary-text-color); background:var(--ha-card-background,var(--card-background-color)); border-radius:var(--ha-card-border-radius,12px); box-shadow:var(--ha-card-box-shadow); overflow:hidden; }
        header { padding:clamp(16px,3cqw,28px); color:var(--text-primary-color,#fff); background:linear-gradient(120deg,var(--primary-color,#1565c0),var(--accent-color,#00897b)); }
        h2,h3,h4,p { margin:0; } header p { margin-top:6px; opacity:.9; }
        nav { display:flex; flex-wrap:wrap; gap:8px; padding:12px 16px; border-bottom:1px solid var(--divider-color); }
        button,select,input { font:inherit; }
        nav button { min-height:42px; padding:0 16px; border:2px solid transparent; border-radius:999px; cursor:pointer; color:var(--primary-text-color); background:var(--secondary-background-color); }
        nav button[aria-selected="true"] { color:var(--text-primary-color,#fff); background:var(--primary-color); }
        button:focus-visible,input:focus-visible,select:focus-visible { outline:3px solid var(--accent-color); outline-offset:2px; }
        .toolbar { display:grid; grid-template-columns:minmax(140px,2fr) minmax(120px,1fr) minmax(120px,1fr); gap:10px; padding:12px 16px; border-bottom:1px solid var(--divider-color); }
        .toolbar label { display:grid; gap:4px; min-width:0; font-size:.78rem; color:var(--secondary-text-color); }
        .toolbar input,.toolbar select { width:100%; min-width:0; min-height:40px; padding:7px 9px; color:var(--primary-text-color); background:var(--card-background-color); border:1px solid var(--divider-color); border-radius:8px; }
        .summary { display:flex; flex-wrap:wrap; gap:8px; padding:12px 16px 0; }
        .summary span { padding:6px 10px; border-radius:8px; background:var(--secondary-background-color); white-space:nowrap; }
        main { min-width:0; padding:16px; overflow-x:hidden; } h3 { margin-bottom:12px; }
        .matrix { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(220px,100%),1fr)); gap:12px; }
        .device-frame { min-width:0; }
        .device { display:grid; width:100%; min-width:0; gap:8px; padding:14px; text-align:start; color:inherit; font:inherit; cursor:pointer; border:1px solid var(--divider-color); border-left:5px solid var(--divider-color); border-radius:10px; background:var(--card-background-color); overflow:hidden; }
        .device-title { display:flex; flex-wrap:wrap; align-items:flex-start; justify-content:space-between; gap:8px; min-width:0; }
        .device strong,.device small,.entities code { overflow-wrap:anywhere; }
        .device small,.entity-count,.scope-note { color:var(--secondary-text-color); }
        .status { display:inline-flex; align-items:center; gap:5px; flex:none; padding:3px 8px; border-radius:999px; font-size:.78rem; background:var(--secondary-background-color); }
        .status-shape { width:1.1em; text-align:center; font-style:normal; font-weight:800; }
        .status-border-healthy { border-left-color:var(--success-color,#2e7d32); } .status-healthy { color:var(--success-color,#2e7d32); }
        .status-border-unavailable { border-left-color:var(--error-color,#c62828); } .status-unavailable { color:var(--error-color,#c62828); }
        .status-border-degraded { border-left-color:var(--warning-color,#ed6c02); } .status-degraded { color:var(--warning-color,#ed6c02); }
        .status-border-unknown { border-left-color:var(--warning-color,#ed6c02); } .status-unknown { color:var(--warning-color,#ed6c02); }
        .status-border-disabled { border-left-color:var(--disabled-text-color,#757575); } .status-disabled { color:var(--disabled-text-color,#757575); }
        .lanes { display:grid; gap:14px; } .lane { min-width:0; padding:12px; border:1px solid var(--divider-color); border-radius:12px; }
        .lane h4 { display:flex; flex-wrap:wrap; justify-content:space-between; min-width:0; margin-bottom:10px; overflow-wrap:anywhere; }
        .lane-devices { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(250px,100%),1fr)); gap:10px; }
        .command-list { display:grid; gap:10px; margin-top:12px; }
        .entities { display:grid; gap:4px; margin:0; padding:0; list-style:none; }
        .entities li { display:flex; flex-wrap:wrap; justify-content:space-between; gap:5px; }
        .orphans { margin-top:14px; padding:12px; border:1px dashed var(--warning-color,#ed6c02); border-radius:10px; } .orphans ul { padding-left:20px; } .orphans li { overflow-wrap:anywhere; }
        .state-message { display:grid; place-items:center; gap:10px; min-height:180px; padding:24px; text-align:center; color:var(--secondary-text-color); }
        .state-message.error { color:var(--error-color,#c62828); } .state-message button { min-height:40px; padding:0 18px; }
        .source-warning { margin:12px 16px 0; padding:10px; border-left:4px solid var(--warning-color,#ed6c02); background:color-mix(in srgb,var(--warning-color,#ed6c02) 12%,transparent); overflow-wrap:anywhere; }
        dialog { width:min(900px,calc(100% - 24px)); max-width:calc(100% - 24px); max-height:calc(100dvh - 24px); padding:0; color:var(--primary-text-color); background:var(--card-background-color,#fff); border:1px solid var(--divider-color,#ccc); border-radius:14px; overflow:auto; }
        dialog::backdrop { background:rgb(0 0 0 / .58); }
        .dialog-content { display:grid; min-width:0; gap:16px; padding:clamp(16px,4vw,28px); overflow-wrap:anywhere; }
        .dialog-heading { display:flex; align-items:flex-start; justify-content:space-between; gap:16px; min-width:0; }
        .dialog-heading > div { min-width:0; } .dialog-heading button { flex:none; min-height:40px; padding:6px 14px; }
        .eyebrow { color:var(--secondary-text-color); font-size:.78rem; text-transform:uppercase; letter-spacing:.08em; }
        .compact .toolbar { grid-template-columns:1fr; } .compact nav button { flex:1 1 90px; padding-inline:8px; }
        @media (max-width:560px) { .toolbar { grid-template-columns:1fr; } nav button { flex:1 1 90px; padding-inline:8px; } header,main { padding:14px; } }
      </style>
      <ha-card class="shell ${this._compact ? "compact" : ""}">
        <header><h2>UNiNUS Device Monitoring Center</h2><p>M3 · 設備詳細資料 · v${CARD_VERSION}</p></header>
        ${this._config.allow_view_switch ? `<nav role="tablist" aria-label="監控檢視">${VIEWS.map((view) => `<button type="button" role="tab" id="monitor-tab-${view.id}" data-view="${view.id}" aria-selected="${this._view === view.id}" tabindex="${this._view === view.id ? 0 : -1}" aria-controls="monitor-view">${view.id} · ${view.label}<small>${view.hint}</small></button>`).join("")}</nav>` : ""}
        <section class="toolbar" aria-label="篩選與排序">
          <label>搜尋設備<input id="device-filter" type="search" value="${this._escape(this._search)}" placeholder="名稱、ID、區域"></label>
          <label>健康狀態<select id="status-filter"><option value="all"${this._statusFilter === "all" ? " selected" : ""}>全部</option><option value="healthy"${this._statusFilter === "healthy" ? " selected" : ""}>健康</option><option value="degraded"${this._statusFilter === "degraded" ? " selected" : ""}>降級</option><option value="unavailable"${this._statusFilter === "unavailable" ? " selected" : ""}>無法使用</option><option value="unknown"${this._statusFilter === "unknown" ? " selected" : ""}>未知</option><option value="disabled"${this._statusFilter === "disabled" ? " selected" : ""}>已停用</option></select></label>
          <label>排序<select id="sort-order"><option value="name"${this._sortOrder === "name" ? " selected" : ""}>名稱</option><option value="status"${this._sortOrder === "status" ? " selected" : ""}>異常優先</option><option value="area"${this._sortOrder === "area" ? " selected" : ""}>區域</option></select></label>
        </section>
        ${this._source === "legacy" ? `<p class="source-warning" role="alert">WebSocket inventory 無法使用；目前為 entity_ids 相容模式 / legacy fallback，並非完整 Registry 設備資料。${this._error ? ` ${this._escape(this._error)}` : ""}</p>` : this._error ? `<p class="source-warning" role="alert">WebSocket: ${this._escape(this._error)}</p>` : ""}
        ${this._detailNotice ? `<p class="detail-notice" role="status">${this._escape(this._detailNotice)}</p>` : ""}
        ${showSummary ? this._summary(devices) : ""}
        <main id="monitor-view"${this._config.allow_view_switch ? ` role="tabpanel" aria-labelledby="monitor-tab-${this._view}"` : ""} aria-live="polite">${this._content(devices)}</main>
        <dialog id="device-detail" aria-labelledby="device-detail-title"></dialog>
      </ha-card>`;
    const selectedDevice = this._selectedDeviceId === null ? null : this._findDevice(this._selectedDeviceId);
    const dialogContent = selectedDevice && this._snapshot?.schema_version === 2 ? this._dialogContent(selectedDevice) : null;
    if (markup === this._renderedMarkup && dialogContent === this._renderedDialogContent) return;
    const renderState = this._captureRenderState();
    this.shadowRoot.innerHTML = markup;
    this._renderedMarkup = markup;
    this._renderedDialogContent = dialogContent;

    this.shadowRoot.querySelectorAll("button[data-view]").forEach((button) => {
      button.addEventListener("click", () => this._selectView(button.dataset.view));
      button.addEventListener("keydown", (event) => this._onViewKeydown(event, button.dataset.view));
    });
    this.shadowRoot.querySelectorAll("button[data-device-id]").forEach((button) => {
      button.addEventListener("click", () => this._openDevice(button.dataset.deviceId, button));
    });
    const detailDialog = this.shadowRoot.querySelector("#device-detail");
    detailDialog?.addEventListener("close", (event) => this._handleDialogClosed(event.currentTarget));
    if (selectedDevice && this._snapshot?.schema_version === 2 && detailDialog) {
      detailDialog.innerHTML = dialogContent;
      this._installDialogHandlers(detailDialog);
      if (!detailDialog.open) detailDialog.showModal();
    }
    const search = this.shadowRoot.querySelector("#device-filter");
    search?.addEventListener("input", (event) => {
      this._search = event.currentTarget.value;
      this._render();
    });
    const status = this.shadowRoot.querySelector("#status-filter");
    status?.addEventListener("change", (event) => {
      this._statusFilter = event.currentTarget.value;
      this._render();
      this.shadowRoot.querySelector("#status-filter")?.focus();
    });
    const sort = this.shadowRoot.querySelector("#sort-order");
    sort?.addEventListener("change", (event) => {
      this._sortOrder = event.currentTarget.value;
      this._render();
      this.shadowRoot.querySelector("#sort-order")?.focus();
    });
    this.shadowRoot.querySelector("#retry-inventory")?.addEventListener("click", () => this._queueRefresh(true));
    this._restoreRenderState(renderState);
  }
}

if (!customElements.get("uninus-device-monitor-card")) {
  customElements.define("uninus-device-monitor-card", UNiNUSDeviceMonitorCard);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((card) => card.type === "uninus-device-monitor-card")) {
  window.customCards.push({
    type: "uninus-device-monitor-card",
    name: "UNiNUS Device Monitoring Center",
    description: "Inventory-backed matrix, zone lanes, and command monitoring views.",
    preview: false,
  });
}
