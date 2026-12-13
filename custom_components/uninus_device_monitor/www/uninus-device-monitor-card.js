const CARD_VERSION = "0.9.5";
const INVENTORY_COMMAND = "uninus_device_monitor/inventory";
const VIEW_ALIASES = Object.freeze({ O: "O", OVERVIEW: "O", A: "A", MATRIX: "A", B: "B", ZONE: "B", C: "C", COMMAND: "C", L: "L", ALERTS: "L", ALERT: "L", M: "M", MONITORING: "M", MONITOR: "M", H: "H", HISTORY: "H" });
const VIEWS = Object.freeze([
  { id: "O", label: "總覽", hint: "Overview" },
  { id: "A", label: "色彩矩陣", hint: "Matrix" },
  { id: "B", label: "區域泳道", hint: "Zone" },
  { id: "L", label: "告警", hint: "Alerts" },
  { id: "M", label: "監控清單", hint: "Monitoring" },
  { id: "H", label: "歷史／匯出", hint: "History" },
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
    this._authority = null;
    this._authorityEpoch = 0;
    this._legacyAuthoritySafe = true;
    this._detached = false;
    this._monitoring = null;
    this._monitoringDraft = null;
    this._scopeFlight = null;
    this._actionServices = null;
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
    this._operationsSnapshot = null;
    this._operationsError = null;
    this._ruleNotificationsSnapshot = null;
    this._ruleNotificationsError = null;
    this._ruleNotificationsRead = null;
    this._ruleNotificationsFloor = 0;
    this._ruleNotificationsSourceFloor = 0;
    this._deniedIdentity = null;
    this._inventoryDenied = false;
    this._permissionNotice = null;
    this._operationsPending = null;
    this._operationsFlight = null;
    this._operationsEpoch = 0;
    this._operationsResolved = new Map();
    this._operationsRevisionFloor = 0;
    this._operationsSourceFloor = 0;
    this._operationsRead = null;
    this._operationsTimer = null;
    this._alertConnected = false;
    this._alertSnapshot = null;
    this._alertError = null;
    this._alertTimer = null;
    this._alertSequence = 0;
    this._adminIdentity = null;
    this._ruleDraft = null;
    this._ruleRevision = null;
    this._alertNotice = null;
    this._alertWriting = false;
    this._editingRuleId = null;
    this._deleteCandidate = null;
    this._closeCandidate = null;
    this._renderedMarkup = null;
    this._renderedDialogContent = null;
    this._historyOpen = false;
    this._historyFilters = { start: "", end: "", rule_id: "", scope: "" };
    this._historyResult = null;
    this._historyError = null;
    this._historyRead = null;
    this._historyPendingCursor = null;
    this._historyExportFormat = "json";
    this._historyExport = null;
    this._historyExportError = null;
    this._historyExportRead = null;
  }

  static getStubConfig() {
    return { default_view: "O", allow_view_switch: true };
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
      normalized[field] = [...new Set(value)].sort();
    }
    const viewKey = String(config.default_view ?? "O").trim().toUpperCase();
    const defaultView = VIEW_ALIASES[viewKey];
    if (!defaultView) {
      throw new Error("default_view must be O/A/B/L/M/H or overview/matrix/zone/alerts/command/monitoring/history");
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
    if (this._authority && this._authority.scope !== this._scopeKey(this._config)) {
      this._replaceAuthority(this._captureAuthority());
      this._syncAlertAccess();
    }
    this._storageKey = `uninus-device-monitor:view:${String(config.storage_key ?? "default")}`;
    const saved = this._config.allow_view_switch ? this._readSavedView() : null;
    this._view = saved ?? defaultView;
    this._render();
    if (this._hass && (previousScope === null || previousScope !== this._scopeKey(this._config))) this._queueRefresh(true);
    if (this._canOperate() && !this._operationsSnapshot && !this._operationsRead && !this._operationsTimer) this._loadOperations();
    if (previousScope !== this._scopeKey(this._config) && this._canOperate() && !this._ruleNotificationsSnapshot && !this._ruleNotificationsRead) this._loadRuleNotifications();
  }

  _scopeKey(config) {
    return JSON.stringify(["device_ids", "area_ids", "label_ids", "entity_ids"]
      .map((field) => [...config[field]].sort()));
  }

  _captureAuthority() {
    return { user: this._hass?.user?.id, admin: this._hass?.user?.is_admin === true,
      transport: this._hass?.connection, connected: this._hass?.connected !== false && this._hass?.connection?.connected !== false,
      scope: this._config ? this._scopeKey(this._config) : null };
  }

  _invalidateAuthority({ revokeLegacy = true } = {}) {
    // A fresh inventory cannot prove cached hass.states permission-safe.
    if (revokeLegacy) this._legacyAuthoritySafe = false;
    if (this._resizeFrame !== undefined) cancelAnimationFrame(this._resizeFrame);
    this._resizeFrame = undefined;
    this._authorityEpoch += 1;
    clearTimeout(this._refreshTimer);
    this._refreshTimer = null;
    this._refreshNeeded = false;
    this._generation += 1;
    this._activeGeneration = null;
    this._monitoring = null;
    this._monitoringDraft = null;
    this._actionServices = null;
    this._actionServicesRead = null;
    this._actionServicesError = null;
    this._snapshot = null;
    this._loading = false;
    this._source = "inventory";
    this._error = null;
    this._dismissDeviceDetail("Selected device is no longer available.");
    this._clearAlerting();
    this._render(true);
  }

  _replaceAuthority(next) {
    // Binding the first scope orders readers, but is neither revocation nor fresh
    // permission proof. Compare captured primitives to catch in-place mutations.
    const initialScopeBinding = this._authority?.scope === null && next.scope !== null
      && Object.keys(next).every(key => key === "scope" || this._authority[key] === next[key]);
    if (!initialScopeBinding) {
      this._deniedIdentity = null;
      this._inventoryDenied = false;
      this._permissionNotice = null;
    }
    this._invalidateAuthority({ revokeLegacy: !initialScopeBinding });
    this._authority = next;
  }

  _ownsAuthority(epoch) {
    return epoch === this._authorityEpoch && !this._detached && this._authority?.connected !== false;
  }

  set hass(hass) {
    const first = !this._hass;
    const statesChanged = this._hass?.states !== hass?.states;
    this._hass = hass;
    const next = this._captureAuthority();
    const changed = this._authority && Object.keys(next).some(key => this._authority[key] !== next[key]);
    if (changed) this._replaceAuthority(next);
    else this._authority = next;
    this._syncAlertAccess();
    if (!this._config) return;
    if (first || changed) this._queueRefresh(true);
    else if (statesChanged) this._queueRefresh(false);
    this._installNativeActionHandlers();

  }

  connectedCallback() {
    this._detached = false;
    this._alertConnected = true;
    this._syncAlertAccess();
    if (typeof ResizeObserver === "function" && !this._resizeObserver) {
      this._resizeObserver = new ResizeObserver((entries) => {
        const width = entries?.[0]?.contentRect?.width ?? this.getBoundingClientRect?.().width ?? 0;
        const compact = width > 0 && width < 560;
        if (compact !== this._compact) {
          const epoch = this._authorityEpoch;
          if (this._resizeFrame !== undefined) cancelAnimationFrame(this._resizeFrame);
          this._resizeFrame = requestAnimationFrame(() => {
            this._resizeFrame = undefined;
            if (!this._ownsAuthority(epoch) || compact === this._compact) return;
            this._compact = compact;
            this._render(true);
          });
        }
      });
      this._resizeObserver.observe(this);
    }
    const missingSnapshot = !this._snapshot && this._activeGeneration === null && this._refreshTimer === null;
    if (this._config && this._hass && (this._refreshNeeded || missingSnapshot)) this._queueRefresh(true);
  }

  disconnectedCallback() {
    this._alertConnected = false;
    this._detached = true;
    this._invalidateAuthority();
    this._refreshNeeded = true;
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

  _canAlert() {
    return this._ownsAuthority(this._authorityEpoch) && this._alertConnected && this._authority?.admin === true && this._hass.user.id !== this._deniedIdentity
      && this._hass.connected !== false && this._hass.connection?.connected !== false;
  }

  _clearAlerting() {
    this._clearOperations();
    clearTimeout(this._alertTimer);
    this._alertTimer = null;
    this._alertSequence += 1;
    this._alertSnapshot = null;
    this._alertError = null;
    this._adminIdentity = null;
    this._resetRuleEditor();
    this._alertWriting = false;
    // History/export is a privileged read surface: revocation clears it all.
    this._historyOpen = false;
    this._historyFilters = { start: "", end: "", rule_id: "", scope: "" };
    this._historyResult = null;
    this._historyError = null;
    this._historyRead = null;
    this._historyPendingCursor = null;
    this._historyExport = null;
    this._historyExportError = null;
    this._historyExportRead = null;
  }

  _syncAlertAccess() {
    const identity = this._canAlert() ? (this._hass.user.id ?? this._hass.user) : null;
    if (identity === this._adminIdentity) return;
    this._clearAlerting();
    this._adminIdentity = identity;
    this._render();
    if (identity !== null) { this._loadAlerting(); this._loadOperations(); this._loadRuleNotifications(); }
  }

  async _loadAlerting() {
    if (!this._canAlert() || this._alertWriting) return;
    clearTimeout(this._alertTimer);
    this._alertTimer = null;
    const epoch = this._authorityEpoch;
    const sequence = ++this._alertSequence;
    try {
      const snapshot = await this._hass.callWS({ type: "uninus_device_monitor/alerting" });
      if (sequence !== this._alertSequence || !this._ownsAuthority(epoch) || !this._canAlert()) return;
      this._acceptAlertSnapshot(snapshot);
      this._alertError = null;
      if (!this._ruleNotificationsSnapshot && !this._ruleNotificationsRead && !this._ruleNotificationsError) this._loadRuleNotifications();
    } catch (error) {
      if (sequence !== this._alertSequence || !this._ownsAuthority(epoch) || !this._canAlert()) return;
      const mapped = this._operationError(error);
      if (mapped.kind === "denied") { this._denyOperations(mapped.message); return; }
      this._alertSnapshot = null;
      this._resetRuleEditor();
      this._alertError = "告警資料無法使用，請重試。";
    } finally {
      if (sequence === this._alertSequence && this._ownsAuthority(epoch) && this._canAlert()) {
        this._render(true);
        this._scheduleAlertPoll();
      }
    }
  }

  _validateOperations(snapshot) {
    const require = condition => { if (!condition) throw new Error("Invalid operations snapshot"); };
    const exact = (value, keys) => value !== null && typeof value === "object" && !Array.isArray(value)
      && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
    const id = value => typeof value === "string" && /^[a-f0-9]{32}$/.test(value);
    const revision = value => Number.isSafeInteger(value) && value >= 0 && value <= 2 ** 53 - 2;
    const text = (value, max) => typeof value === "string" && value.trim().length > 0
      && Array.from(value).length <= max && !/[\u0000-\u001f]/.test(value)
      && !["{{", "{%", "://"].some(token => value.includes(token));
    const utc = value => typeof value === "string" && value.length <= 40
      && /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value)
      && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0, 19) === value.slice(0, 19).replace(" ", "T")
      && Date.parse(value) >= 0 && Date.parse(value) <= 253402300799999;
    // Preserve Python datetime microsecond ordering; Date.parse truncates it.
    const time = value => value.slice(0, 19).replace(" ", "T") + "." + (value.match(/\.(\d+)/)?.[1] ?? "").padEnd(6, "0");
    const operationUTC = value => utc(value) && Date.parse(value.slice(0, 19).replace(" ", "T") + "Z") / 1000
      + Number("0." + (value.match(/\.(\d+)/)?.[1] ?? "0")) <= 253402300799;
    require(exact(snapshot, ["schema_version", "revision", "source_revision", "available", "error", "alerts", "audit"]));
    require(snapshot.schema_version === 1 && revision(snapshot.revision) && revision(snapshot.source_revision));
    require(typeof snapshot.available === "boolean" && (snapshot.available ? snapshot.error === null
      : ["not_loaded", "storage_invalid", "storage_unavailable", "source_unavailable"].includes(snapshot.error)));
    require(Array.isArray(snapshot.alerts) && snapshot.alerts.length <= 500 && Array.isArray(snapshot.audit) && snapshot.audit.length <= 500);
    if (!snapshot.available) {
      require(snapshot.alerts.length === 0 && snapshot.audit.length === 0);
      throw new Error("Operations unavailable");
    }
    const alerts = new Map(), acks = new Map(), ackRequests = new Set(), activeRules = new Set();
    for (const alert of snapshot.alerts) {
      require(exact(alert, ["id", "rule_id", "entity_id", "name", "severity", "status", "opened_at", "updated_at", "resolved_at", "value", "reason", "action_status", "condition_status", "acknowledgement"]));
      require(id(alert.id) && !alerts.has(alert.id)); alerts.set(alert.id, alert);
      require(typeof alert.rule_id === "string" && /^[a-z0-9_-]{1,64}$/.test(alert.rule_id));
      require(typeof alert.entity_id === "string" && alert.entity_id.length <= 255 && /^[a-z_][a-z0-9_]*\.[a-z0-9_]+$/.test(alert.entity_id));
      require(text(alert.name, 120) && ["warning", "critical"].includes(alert.severity));
      require(typeof alert.value === "number" && Number.isFinite(alert.value));
      require(utc(alert.opened_at) && utc(alert.updated_at));
      require(["condition_met", "source_unavailable", "recovered", "rule_changed", "rule_deleted", "not_monitored", "source_identity_changed"].includes(alert.reason));
      require(["none", "pending", "succeeded", "failed", "suppressed", "interrupted"].includes(alert.action_status));
      require(["active", "resolved"].includes(alert.condition_status));
      require(alert.condition_status === "resolved" ? utc(alert.resolved_at) : alert.resolved_at === null);
      if (alert.condition_status === "active") { require(!activeRules.has(alert.rule_id)); activeRules.add(alert.rule_id); }
      const ack = alert.acknowledgement;
      if (ack !== null) {
        require(exact(ack, ["actor_user_id", "acknowledged_at", "request_id"]));
        require(id(ack.actor_user_id) && id(ack.request_id) && operationUTC(ack.acknowledged_at) && !ackRequests.has(ack.request_id));
        ackRequests.add(ack.request_id); acks.set(alert.id, ack);
      }
      require(alert.status === (alert.condition_status === "resolved" ? "resolved" : ack === null ? "active" : "acknowledged"));
    }
    require(snapshot.audit.length === Math.min(snapshot.revision, 500));
    const requests = new Map(), originals = new Set(), seen = new Set();
    const first = snapshot.revision - snapshot.audit.length + 1;
    let lastTime = "";
    for (const [offset, entry] of snapshot.audit.entries()) {
      require(exact(entry, ["request_id", "alert_id", "actor_user_id", "action", "expected_revision", "revision", "occurred_at", "outcome"]));
      require(id(entry.request_id) && id(entry.alert_id) && id(entry.actor_user_id));
      require(revision(entry.expected_revision) && revision(entry.revision) && entry.revision === first + offset && entry.expected_revision === entry.revision - 1);
      require(entry.action === "acknowledge" && ["acknowledged", "already_acknowledged"].includes(entry.outcome));
      require(!requests.has(entry.request_id) && operationUTC(entry.occurred_at) && time(entry.occurred_at) >= lastTime);
      requests.set(entry.request_id, entry); lastTime = time(entry.occurred_at);
      const ack = acks.get(entry.alert_id);
      require(!alerts.has(entry.alert_id) || ack !== undefined);
      if (entry.outcome === "acknowledged") {
        require(!seen.has(entry.alert_id)); originals.add(entry.alert_id);
        if (ack) require(ack.actor_user_id === entry.actor_user_id && ack.request_id === entry.request_id && ack.acknowledged_at === entry.occurred_at);
      } else {
        require(first > 1 || originals.has(entry.alert_id));
        if (ack) require(ack.request_id !== entry.request_id && time(ack.acknowledged_at) <= lastTime);
      }
      seen.add(entry.alert_id);
    }
    for (const [alertId, ack] of acks) {
      const original = requests.get(ack.request_id);
      if (original) require(original.alert_id === alertId && original.outcome === "acknowledged"
        && original.actor_user_id === ack.actor_user_id && original.occurred_at === ack.acknowledged_at);
      else require(snapshot.revision > 500 && time(ack.acknowledged_at) <= time(snapshot.audit[0].occurred_at));
    }
    return JSON.parse(JSON.stringify(snapshot));
  }

  _rememberResolved(alerts) {
    const fields = ["id", "rule_id", "entity_id", "name", "severity", "status", "opened_at", "updated_at", "resolved_at", "value", "reason", "action_status"];
    for (const alert of alerts) if ((alert.condition_status ?? alert.status) === "resolved") {
      // M4 is a separate, older read contract. Import only valid source facts,
      // never its undeclared properties or acknowledgement metadata.
      const source = { ...Object.fromEntries(fields.map(key => [key, alert[key]])), status: "resolved", condition_status: "resolved", acknowledgement: null };
      try {
        const checked = this._validateOperations({ schema_version: 1, revision: 0, source_revision: 0, available: true, error: null, alerts: [source], audit: [] });
        this._operationsResolved.set(alert.id, checked.alerts[0]);
      } catch (_error) { /* Malformed M4 facts cannot enter operations state. */ }
    }
    while (this._operationsResolved.size > 500) this._operationsResolved.delete(this._operationsResolved.keys().next().value);
  }

  _applyTerminalConditions(snapshot) {
    snapshot.alerts = snapshot.alerts.map(alert => {
      const terminal = this._operationsResolved.get(alert.id);
      return terminal ? { ...terminal, acknowledgement: alert.acknowledgement, condition_status: "resolved", status: "resolved" } : alert;
    });
  }

  _acceptOperations(snapshot) {
    if (snapshot.revision < this._operationsRevisionFloor || snapshot.source_revision < this._operationsSourceFloor
      || snapshot.source_revision < (this._alertSnapshot?.revision ?? 0)) throw new Error("Stale operations snapshot");
    this._operationsRevisionFloor = snapshot.revision;
    this._operationsSourceFloor = snapshot.source_revision;
    this._rememberResolved(snapshot.alerts);
    this._applyTerminalConditions(snapshot);
    this._operationsSnapshot = snapshot;
  }

  _persistentAlerts() {
    return this._operationsSnapshot?.alerts ?? (this._alertSnapshot?.alerts ?? []).map(alert => this._operationsResolved.get(alert.id) ?? alert);
  }

  _operationError(error) {
    const value = error?.error ?? error;
    const denied = ["unauthorized", "forbidden"].includes(value?.code)
      || value?.code === "home_assistant_error" && value?.message === "Unauthorized" && !value?.translation_domain;
    if (denied) return { kind: "denied", message: "管理員權限不足，已清除告警與確認資料。" };
    if (value?.translation_domain === "uninus_device_monitor") {
      if (value.code === "service_validation_error" && value.translation_key === "operation_conflict") return { kind: "conflict", message: "版本衝突：已重讀確認資料；本次不會自動重送。請檢查後再操作。" };
      if (value.code === "service_validation_error" && value.translation_key === "operation_invalid") return { kind: "invalid", message: "確認驗證失敗；請重讀並檢查告警條件。" };
      if (value.code === "service_validation_error" && value.translation_key === "operation_unavailable") return { kind: "unavailable", message: "確認資料無法使用；未確認持久儲存，請重讀。" };
    }
    if (value?.code === "invalid_format") return { kind: "invalid", message: "確認請求格式錯誤；未確認持久儲存。" };
    if (value?.code === "service_validation_error" && value.translation_domain === "homeassistant" && value.translation_key === "service_lacks_response_request") return { kind: "invalid", message: "確認回應格式不相容；未確認持久儲存。" };
    return { kind: "failed", message: "未確認持久儲存；請重讀後重試。" };
  }

  _denyOperations(message, inventoryDenied = false) {
    this._deniedIdentity = this._authority?.user;
    this._inventoryDenied = inventoryDenied;
    this._invalidateAuthority();
    this._alertError = message;
    this._permissionNotice = message;
    this._error = message;
    this._render(true);
    // An admin-route denial does not establish that ordinary inventory is forbidden.
    // Only one replacement read is started; inventory's own denial latches it off.
    if (!inventoryDenied) this._queueRefresh(true);
  }

  _canOperate() {
    return Boolean(this._config) && this._canAlert() && typeof this._hass.user.id === "string" && /^[a-f0-9]{32}$/.test(this._hass.user.id);
  }

  _clearOperations() {
    this._ruleNotificationsSnapshot = null;
    this._ruleNotificationsError = null;
    this._ruleNotificationsRead = null;
    this._ruleNotificationsFloor = 0;
    this._ruleNotificationsSourceFloor = 0;
    if (this._operationsPending) {
      clearTimeout(this._operationsPending.timeout);
      this._operationsPending.timeout = null;
    }
    clearTimeout(this._operationsTimer);
    this._operationsTimer = null;
    this._operationsEpoch += 1;
    this._operationsResolved.clear();
    this._operationsRevisionFloor = 0;
    this._operationsSourceFloor = 0;
    this._operationsRead = null;
    this._operationsPending = null;
    this._operationsSnapshot = null;
    this._operationsError = null;
    // A dispatched native service is not canceled by UI ownership loss.
    // _operationsFlight is deliberately retained until that promise settles.
  }

  _operationOwner() {
    return { epoch: this._authorityEpoch, user: this._authority?.user };
  }

  _ownsOperation(owner) {
    return this._canOperate() && this._ownsAuthority(owner.epoch);
  }

  _scheduleOperationsPoll() {
    clearTimeout(this._operationsTimer);
    this._operationsTimer = null;
    if (!this._canOperate()) return;
    const owner = this._operationOwner();
    const timer = setTimeout(() => {
      if (!this._ownsOperation(owner) || this._operationsTimer !== timer) return;
      this._operationsTimer = null;
      this._loadOperations();
      this._loadRuleNotifications();
    }, 30000);
    this._operationsTimer = timer;
    timer?.unref?.();
  }

  async _loadOperations() {
    if (!this._canOperate() || this._operationsRead) return;
    clearTimeout(this._operationsTimer);
    this._operationsTimer = null;
    const owner = this._operationOwner();
    this._operationsRead = owner;
    try {
      const snapshot = await this._hass.callWS({ type: "uninus_device_monitor/operations" });
      if (!this._ownsOperation(owner) || this._operationsRead !== owner) return;
      this._acceptOperations(this._validateOperations(snapshot));
      this._operationsError = null;
    } catch (error) {
      if (!this._ownsOperation(owner) || this._operationsRead !== owner) return;
      const mapped = this._operationError(error);
      if (mapped.kind === "denied") { this._denyOperations(mapped.message); return; }
      this._operationsSnapshot = null;
      this._operationsError = "確認資料無法使用，請重試；不是空白健康清單。";
    } finally {
      if (this._operationsRead === owner && this._ownsOperation(owner)) {
        this._operationsRead = null;
        this._render(true);
        this._scheduleOperationsPoll();
      }
    }
  }

  _validateRuleNotifications(snapshot) {
    const require = value => { if (!value) throw new Error("Invalid rule notifications snapshot"); };
    const exact = (value, keys) => value !== null && typeof value === "object" && !Array.isArray(value)
      && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
    const id = value => typeof value === "string" && /^[a-f0-9]{32}$/.test(value);
    const rule = value => typeof value === "string" && /^[a-z0-9_-]{1,64}$/.test(value);
    const revision = value => Number.isSafeInteger(value) && value >= 0 && value <= 2 ** 53 - 2;
    const utc = value => typeof value === "string" && /^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value)
      && Number.isFinite(Date.parse(value)) && Date.parse(value) >= 0 && Date.parse(value) <= 253402300799000
      && new Date(value).toISOString().slice(0, 19) === value.slice(0, 19);
    const time = value => value.slice(0, 19) + "." + (value.match(/\.(\d+)/)?.[1] ?? "").padEnd(6, "0");
    // M5-B3 closure reason mirrors the backend validate_closure: 1..240 code
    // points, non-blank, and no Unicode Cc/Cf/Cs code points. The banned-class
    // ranges below are generated from Python unicodedata (exact, not approximated).
    // A single /u regex is required: without /u the engine matches UTF-16 code
    // units, so the \u{D800}-\u{DFFF} (Cs) range would wrongly reject every
    // well-formed supplementary pair; /u matches whole code points instead.
    const closureReason = value => typeof value === "string"
      && Array.from(value).length <= 240 && value.trim().length > 0
      && !/[\u{0}-\u{1F}\u{7F}-\u{9F}\u{AD}\u{600}-\u{605}\u{61C}\u{6DD}\u{70F}\u{890}-\u{891}\u{8E2}\u{180E}\u{200B}-\u{200F}\u{202A}-\u{202E}\u{2060}-\u{2064}\u{2066}-\u{206F}\u{D800}-\u{DFFF}\u{FEFF}\u{FFF9}-\u{FFFB}\u{110BD}\u{110CD}\u{13430}-\u{1343F}\u{1BCA0}-\u{1BCA3}\u{1D173}-\u{1D17A}\u{E0001}\u{E0020}-\u{E007F}]/u.test(value);
    require(exact(snapshot, ["schema_version", "revision", "source_revision", "available", "error", "clock_floor", "default_duration_seconds", "policies", "closures", "audit"]));
    require(snapshot.schema_version === 1 && revision(snapshot.revision) && revision(snapshot.source_revision));
    require(snapshot.available === true && snapshot.error === null && utc(snapshot.clock_floor));
    require(Number.isSafeInteger(snapshot.default_duration_seconds) && snapshot.default_duration_seconds >= 60 && snapshot.default_duration_seconds <= 604800);
    require(Array.isArray(snapshot.policies) && snapshot.policies.length <= 1100);
    // M5-B3: closures are incident-ID-keyed manual-close metadata; the shape is
    // strict and bounded, and unknown policy capabilities still fail closed.
    require(snapshot.closures !== null && typeof snapshot.closures === "object"
      && !Array.isArray(snapshot.closures) && Object.keys(snapshot.closures).length <= 500);
    const closureRequests = new Set();
    for (const [incidentId, closure] of Object.entries(snapshot.closures)) {
      require(id(incidentId));
      require(exact(closure, ["actor_user_id", "closed_at", "request_id", "reason"]));
      require(id(closure.actor_user_id) && id(closure.request_id) && utc(closure.closed_at)
        && closureReason(closure.reason));
      require(!closureRequests.has(closure.request_id));
      closureRequests.add(closure.request_id);
    }
    require(Array.isArray(snapshot.audit) && snapshot.audit.length === Math.min(snapshot.revision, 500));
    // B4 accepts rule, device and incident policy records; the per-rule toggle
    // stays rule-scoped and anything else still fails closed locally.
    const scopeOf = value => ["rule", "device", "incident"].includes(value);
    const targetOk = (scope, target_id) => (scope === "rule" ? rule(target_id) : id(target_id));
    const targets = new Set(), requests = new Set();
    for (const policy of snapshot.policies) {
      require(exact(policy, ["policy_id", "scope", "target_id", "actor_user_id", "created_at", "expires_at", "request_id"]));
      require(id(policy.policy_id) && policy.policy_id === policy.request_id && id(policy.actor_user_id)
        && scopeOf(policy.scope) && targetOk(policy.scope, policy.target_id)
        && !targets.has(policy.scope + ":" + policy.target_id));
      require(utc(policy.created_at) && utc(policy.expires_at) && time(policy.created_at) <= time(snapshot.clock_floor)
        && time(policy.expires_at) > time(snapshot.clock_floor));
      const duration = (Date.parse(policy.expires_at) - Date.parse(policy.created_at)) / 1000;
      require(Number.isInteger(duration) && duration >= 60 && duration <= 604800
        && time(policy.created_at).slice(20) === time(policy.expires_at).slice(20));
      targets.add(policy.scope + ":" + policy.target_id);
    }
    let previous = "";
    for (const [index, row] of snapshot.audit.entries()) {
      require(exact(row, ["request_id", "actor_kind", "actor_user_id", "action", "target", "parameters", "expected_revision", "revision", "occurred_at", "outcome"]));
      require(revision(row.revision) && row.revision === snapshot.revision - snapshot.audit.length + index + 1
        && row.expected_revision === row.revision - 1 && utc(row.occurred_at)
        && time(row.occurred_at) >= previous && time(row.occurred_at) <= time(snapshot.clock_floor));
      require(exact(row.target, ["scope", "target_id"]) && scopeOf(row.target.scope)
        && targetOk(row.target.scope, row.target.target_id));
      // M5-B3: close_alert rows always target an incident.
      if (row.action === "close_alert") require(row.target.scope === "incident" && id(row.target.target_id));
      if (row.actor_kind === "human") {
        require(id(row.request_id) && id(row.actor_user_id) && !requests.has(row.request_id));
        requests.add(row.request_id);
        if (row.action === "set_suppression") {
          require(row.outcome === "set" && Number.isInteger(row.parameters.duration_seconds)
            && row.parameters.duration_seconds >= 60 && row.parameters.duration_seconds <= 604800);
          // Union of the B1 ttl_source and B4 include_siblings audit shapes;
          // pre-B1 duration-only rows stay valid.
          const pk = Object.keys(row.parameters);
          require(pk.includes("duration_seconds")
            && pk.every(key => ["duration_seconds", "ttl_source", "include_siblings"].includes(key)));
          // B1: new rows record ttl_source; pre-B1 duration-only rows stay valid.
          if (Object.hasOwn(row.parameters, "ttl_source"))
            require(["service", "entry_option", "default"].includes(row.parameters.ttl_source));
          // B4: the sparse sibling linkage rides the audit parameters only.
          if (Object.hasOwn(row.parameters, "include_siblings"))
            require(row.parameters.include_siblings === true && row.target.scope === "rule");
        }
        else if (row.action === "clear_suppression") require(["cleared", "already_clear"].includes(row.outcome) && exact(row.parameters, []));
        else if (row.action === "close_alert") require(["closed", "already_closed"].includes(row.outcome)
          && exact(row.parameters, ["confirm_condition_active", "reason"])
          && row.parameters.confirm_condition_active === true && closureReason(row.parameters.reason));
        else require(false);
      } else {
        require(row.actor_kind === "system" && row.request_id === null && row.actor_user_id === null);
        if (row.action === "expire_suppression") require(row.outcome === "expired" && exact(row.parameters, ["policy_id", "expires_at"])
          && id(row.parameters.policy_id) && utc(row.parameters.expires_at) && time(row.parameters.expires_at) <= time(row.occurred_at));
        else require(row.action === "retire_rule" && row.outcome === "retired" && exact(row.parameters, ["cause"]) && row.parameters.cause === "rule_write_attempt");
      }
      previous = time(row.occurred_at);
    }
    return JSON.parse(JSON.stringify(snapshot));
  }

  _acceptRuleNotifications(snapshot) {
    const accepted = this._validateRuleNotifications(snapshot);
    if (accepted.revision < this._ruleNotificationsFloor || accepted.source_revision < this._ruleNotificationsSourceFloor
      || accepted.source_revision < (this._alertSnapshot?.revision ?? 0)) throw new Error("Stale rule notifications snapshot");
    this._ruleNotificationsFloor = accepted.revision;
    this._ruleNotificationsSourceFloor = accepted.source_revision;
    this._ruleNotificationsSnapshot = accepted;
  }

  async _loadRuleNotifications() {
    if (!this._canOperate() || !this._alertSnapshot
      || this._ruleNotificationsRead || this._operationsFlight?.rule) return;
    const owner = this._operationOwner();
    this._ruleNotificationsRead = owner;
    try {
      const snapshot = await this._hass.callWS({ type: "uninus_device_monitor/rule_notifications" });
      if (!this._ownsOperation(owner) || this._ruleNotificationsRead !== owner) return;
      this._acceptRuleNotifications(snapshot);
      this._ruleNotificationsError = null;
    } catch (error) {
      if (!this._ownsOperation(owner) || this._ruleNotificationsRead !== owner) return;
      const mapped = this._operationError(error);
      if (mapped.kind === "denied") { this._denyOperations(mapped.message); return; }
      this._ruleNotificationsSnapshot = null;
      this._ruleNotificationsError = "此規則通知暫停資料無法使用；請重讀。";
    } finally {
      if (this._ownsOperation(owner) && this._ruleNotificationsRead === owner) {
        this._ruleNotificationsRead = null;
        this._render(true);
      }
    }
  }

  _formatPauseDuration(seconds) {
    const total = Math.max(0, Math.floor(seconds));
    const days = Math.floor(total / 86400);
    const hours = Math.floor((total % 86400) / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const secs = total % 60;
    const parts = [];
    if (days) parts.push(`${days} 天`);
    if (hours) parts.push(`${hours} 小時`);
    if (minutes) parts.push(`${minutes} 分`);
    if (secs || parts.length === 0) parts.push(`${secs} 秒`);
    return parts.join(" ");
  }

  _ruleNotificationsContent(rule) {
    if (!this._canOperate()) return "";
    const snapshot = this._ruleNotificationsSnapshot;
    const policy = snapshot?.policies.find(item => item.scope === "rule" && item.target_id === rule.id);
    const siblings = Boolean(policy) && snapshot.audit.some(row => row.request_id === policy.policy_id
      && row.action === "set_suppression" && row.parameters.include_siblings === true);
    const ready = snapshot && snapshot.source_revision === this._alertSnapshot?.revision;
    // B1: remaining time is computed at render from the cached expiry; the
    // display is only replaced by an authoritative read (existing contract).
    // B4: a sibling-linked pause keeps its own "已暫停至" wording plus the
    // same-device linkage hint.
    let status;
    if (policy && siblings) {
      status = `此規則通知已暫停至 ${this._alertText(policy.expires_at)}（含同設備 sibling）`;
    } else if (policy) {
      const remaining = Math.ceil((Date.parse(policy.expires_at) - Date.now()) / 1000);
      status = remaining > 0
        ? `此規則通知已暫停，剩餘 ${this._formatPauseDuration(remaining)}（至 ${this._alertText(policy.expires_at)}）`
        : `此規則通知暫停已到期（至 ${this._alertText(policy.expires_at)}）；請重讀確認`;
    } else {
      status = ready ? "此規則通知未暫停" : "此規則通知暫停狀態無法使用";
    }
    const label = policy ? "取消暫停"
      : snapshot ? `暫停此規則通知（預設 ${this._formatPauseDuration(snapshot.default_duration_seconds)}）`
      : "暫停此規則通知";
    return `<p>${status}</p>
      <div class="rule-actions"><button id="rule-notifications-${rule.id}" data-rule-notifications="${rule.id}" type="button" ${!ready || this._operationsFlight || this._alertWriting ? "disabled" : ""}>${label}</button></div>`;
  }

  _ruleNotificationsHistory() {
    if (!this._canOperate()) return "";
    const labels = { set_suppression: "暫停此規則通知", clear_suppression: "取消暫停", expire_suppression: "暫停到期", retire_rule: "規則變更取消暫停", close_alert: "手動結案" };
    const results = { set: "已暫停", cleared: "已取消", already_clear: "原已取消", expired: "已到期", retired: "已撤銷", closed: "已結案", already_closed: "原已結案" };
    const sources = { service: "指定時長", entry_option: "整合設定", default: "預設" };
    const scopeTags = { rule: "", device: "・裝置範圍", incident: "・事件範圍" };
    return `${this._ruleNotificationsError ? `<p role="alert">${this._alertText(this._ruleNotificationsError)}</p>` : ""}
      <button type="button" id="retry-rule-notifications">重讀通知暫停資料</button>
      <h4>最近規則通知操作（最多5筆）</h4><ul>${(this._ruleNotificationsSnapshot?.audit ?? []).slice(-5).reverse().map(row => `<li>${this._alertText(row.target.target_id)}${scopeTags[row.target.scope]} · ${labels[row.action]}${row.action === "set_suppression" && row.parameters.include_siblings === true ? "・含同設備" : ""}${row.action === "set_suppression" ? ` ${row.parameters.duration_seconds} 秒${sources[row.parameters.ttl_source] ? `（${sources[row.parameters.ttl_source]}）` : ""}` : ""} · ${row.actor_kind === "system" ? "系統" : this._alertText(row.actor_user_id)} · ${this._alertText(row.occurred_at)} · ${results[row.outcome]}</li>`).join("") || "<li>無可用紀錄</li>"}</ul>`;
  }

  // M5-B5 advanced history/export: one strict validator per wire contract.
  // The history feed merges the three ledgers into one timeline; every
  // record is a closed key set, and the rendered order must match the
  // server's float-safe keyset order (parsed-datetime exact, tie-broken).
  _validateHistory(snapshot) {
    const require = condition => { if (!condition) throw new Error("Invalid history feed"); };
    const exact = (value, keys) => value !== null && typeof value === "object" && !Array.isArray(value)
      && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
    const id = value => typeof value === "string" && /^[a-f0-9]{32}$/.test(value);
    const rule = value => typeof value === "string" && /^[a-z0-9_-]{1,64}$/.test(value);
    const revision = value => Number.isSafeInteger(value) && value >= 0 && value <= 2 ** 53 - 2;
    const utc = value => typeof value === "string" && /^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value)
      && Number.isFinite(Date.parse(value)) && Date.parse(value) >= 0 && Date.parse(value) <= 253402300799000
      && new Date(value).toISOString().slice(0, 19) === value.slice(0, 19);
    // Preserve Python datetime microsecond ordering; Date.parse truncates it.
    const time = value => value.slice(0, 19) + "." + (value.match(/\.(\d+)/)?.[1] ?? "").padEnd(6, "0");
    const finite = value => typeof value === "number" && Number.isFinite(value);
    const errors = ["not_loaded", "storage_invalid", "storage_unavailable", "source_unavailable", "clock_invalid", "maintenance_unavailable", "stopped", "unloading"];
    const scopes = ["rule", "device", "incident"];
    require(exact(snapshot, ["schema_version", "available", "error", "filters", "records", "next_cursor", "total_matched"]));
    require(snapshot.schema_version === 1 && typeof snapshot.available === "boolean");
    require(snapshot.available ? snapshot.error === null : errors.includes(snapshot.error));
    require(exact(snapshot.filters, ["start", "end", "rule_id", "scope"]));
    for (const key of ["start", "end"]) require(snapshot.filters[key] === null || utc(snapshot.filters[key]));
    require(snapshot.filters.rule_id === null || rule(snapshot.filters.rule_id));
    require(snapshot.filters.scope === null || scopes.includes(snapshot.filters.scope));
    require(Array.isArray(snapshot.records) && snapshot.records.length <= 500);
    require(Number.isSafeInteger(snapshot.total_matched) && snapshot.total_matched >= snapshot.records.length);
    require(snapshot.next_cursor === null
      || (typeof snapshot.next_cursor === "string" && snapshot.next_cursor.length >= 1 && snapshot.next_cursor.length <= 2048));
    if (!snapshot.available) {
      require(snapshot.records.length === 0 && snapshot.next_cursor === null && snapshot.total_matched === 0);
    }
    const reasons = ["condition_met", "source_unavailable", "recovered", "rule_changed", "rule_deleted", "not_monitored", "source_identity_changed"];
    const actionStatuses = ["none", "pending", "succeeded", "failed", "suppressed", "interrupted"];
    const ranks = { alert: 0, acknowledge: 1, policy: 2 };
    let previous = "";
    for (const record of snapshot.records) {
      require(record !== null && typeof record === "object" && !Array.isArray(record));
      const rank = ranks[record.kind];
      require(rank !== undefined);
      if (record.kind === "alert") {
        require(exact(record, ["kind", "id", "rule_id", "entity_id", "name", "severity", "status", "opened_at", "updated_at", "resolved_at", "value", "reason", "action_status"]));
        require(id(record.id) && rule(record.rule_id));
        require(typeof record.entity_id === "string" && record.entity_id.length <= 255 && /^[a-z_][a-z0-9_]*\.[a-z0-9_]+$/.test(record.entity_id));
        require(typeof record.name === "string" && record.name.trim().length > 0 && Array.from(record.name).length <= 120);
        require(["warning", "critical"].includes(record.severity) && ["active", "resolved"].includes(record.status));
        require(utc(record.opened_at) && utc(record.updated_at));
        require(record.status === "resolved" ? utc(record.resolved_at) : record.resolved_at === null);
        require(finite(record.value) && reasons.includes(record.reason) && actionStatuses.includes(record.action_status));
      } else if (record.kind === "acknowledge") {
        require(exact(record, ["kind", "request_id", "alert_id", "actor_user_id", "action", "expected_revision", "revision", "occurred_at", "outcome"]));
        require(id(record.request_id) && id(record.alert_id) && id(record.actor_user_id));
        require(record.action === "acknowledge" && ["acknowledged", "already_acknowledged"].includes(record.outcome));
        require(revision(record.expected_revision) && revision(record.revision) && utc(record.occurred_at));
      } else {
        require(exact(record, ["kind", "request_id", "actor_kind", "actor_user_id", "action", "target", "parameters", "expected_revision", "revision", "occurred_at", "outcome"]));
        require(record.actor_kind === "human" || record.actor_kind === "system");
        require(record.actor_kind === "human"
          ? id(record.request_id) && id(record.actor_user_id)
          : record.request_id === null && record.actor_user_id === null);
        require(typeof record.action === "string" && record.action.trim().length > 0 && record.action.length <= 64);
        require(exact(record.target, ["scope", "target_id"]) && scopes.includes(record.target.scope));
        require(record.target.scope === "rule" ? rule(record.target.target_id) : id(record.target.target_id));
        require(record.parameters !== null && typeof record.parameters === "object" && !Array.isArray(record.parameters));
        require(revision(record.expected_revision) && revision(record.revision) && utc(record.occurred_at));
        require(typeof record.outcome === "string" && record.outcome.trim().length > 0 && record.outcome.length <= 64);
      }
      const occurred = record.kind === "alert" ? record.opened_at : record.occurred_at;
      const tie = record.kind === "alert" ? record.id
        : record.kind === "acknowledge" ? record.request_id
          : record.request_id ?? "sys:" + String(record.revision).padStart(16, "0");
      const key = time(occurred) + "|" + rank + "|" + tie;
      require(previous === "" || key >= previous);
      previous = key;
    }
    return JSON.parse(JSON.stringify(snapshot));
  }

  _validateExport(snapshot) {
    const require = condition => { if (!condition) throw new Error("Invalid history export"); };
    const exact = (value, keys) => value !== null && typeof value === "object" && !Array.isArray(value)
      && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
    const rule = value => typeof value === "string" && /^[a-z0-9_-]{1,64}$/.test(value);
    const utc = value => typeof value === "string" && /^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value)
      && Number.isFinite(Date.parse(value)) && Date.parse(value) >= 0 && Date.parse(value) <= 253402300799000
      && new Date(value).toISOString().slice(0, 19) === value.slice(0, 19);
    const errors = ["not_loaded", "storage_invalid", "storage_unavailable", "source_unavailable", "clock_invalid", "maintenance_unavailable", "stopped", "unloading"];
    const scopes = ["rule", "device", "incident"];
    const header = "kind,record_id,name,rule_id,entity_id,severity,status,opened_at,updated_at,resolved_at,value,reason,action_status,request_id,alert_id,actor_kind,actor_user_id,action,target_scope,target_id,parameters,expected_revision,revision,occurred_at,outcome";
    require(exact(snapshot, ["schema_version", "available", "error", "format", "filename", "content", "encoding", "sha256", "byte_length", "record_count", "filters"]));
    require(snapshot.schema_version === 1 && typeof snapshot.available === "boolean");
    require(["json", "csv"].includes(snapshot.format) && snapshot.encoding === "utf-8");
    require(exact(snapshot.filters, ["start", "end", "rule_id", "scope"]));
    for (const key of ["start", "end"]) require(snapshot.filters[key] === null || utc(snapshot.filters[key]));
    require(snapshot.filters.rule_id === null || rule(snapshot.filters.rule_id));
    require(snapshot.filters.scope === null || scopes.includes(snapshot.filters.scope));
    require(Number.isSafeInteger(snapshot.record_count) && snapshot.record_count >= 0 && snapshot.record_count <= 1500);
    require(typeof snapshot.content === "string");
    if (!snapshot.available) {
      require(errors.includes(snapshot.error));
      require(snapshot.filename === null && snapshot.content === "" && snapshot.sha256 === null
        && snapshot.byte_length === 0 && snapshot.record_count === 0);
      return JSON.parse(JSON.stringify(snapshot));
    }
    require(snapshot.error === null);
    require(snapshot.filename === `uninus-history-export.${snapshot.format}`);
    require(typeof snapshot.sha256 === "string" && /^[a-f0-9]{64}$/.test(snapshot.sha256));
    require(Number.isSafeInteger(snapshot.byte_length) && snapshot.byte_length >= 0);
    require(new TextEncoder().encode(snapshot.content).length === snapshot.byte_length);
    if (snapshot.format === "json") {
      let payload = null;
      try { payload = JSON.parse(snapshot.content); } catch (_error) { payload = null; }
      require(payload !== null && payload.schema_version === 1 && payload.export !== null && typeof payload.export === "object");
      require(payload.export.format === "json" && payload.export.record_count === snapshot.record_count);
      require(Array.isArray(payload.export.records) && payload.export.records.length === snapshot.record_count);
    } else {
      const lines = snapshot.content.split("\n");
      require(lines.at(-1) === "");
      const rows = lines.slice(0, -1);
      require(rows.length === snapshot.record_count + 1);
      require(rows[0] === header);
    }
    return JSON.parse(JSON.stringify(snapshot));
  }

  _historyRecordLine(record) {
    if (record.kind === "alert") {
      return `<strong>告警</strong> · ${this._alertText(record.name, 120)} · ${this._alertText(record.rule_id, 64)} · ${this._alertText(record.entity_id)} · ${this._alertText(record.status)} · ${this._alertText(record.reason)} · ${this._alertText(record.opened_at)}`;
    }
    if (record.kind === "acknowledge") {
      return `<strong>確認紀錄</strong> · ${this._alertText(record.alert_id, 32)} · actor ${this._alertText(record.actor_user_id, 32)} · ${this._alertText(record.outcome, 32)} · ${this._alertText(record.occurred_at)}`;
    }
    const actor = record.actor_kind === "system" ? "系統" : `actor ${this._alertText(record.actor_user_id, 32)}`;
    return `<strong>操作</strong> · ${this._alertText(record.action, 64)} · ${this._alertText(record.target.scope, 16)}:${this._alertText(record.target.target_id, 64)} · ${actor} · ${this._alertText(record.outcome, 32)} · ${this._alertText(record.occurred_at)}`;
  }

  _historyContent() {
    if (!this._canAlert()) return "";
    const filters = this._historyFilters;
    const result = this._historyResult;
    const busy = Boolean(this._historyRead);
    const exportBusy = Boolean(this._historyExportRead);
    return `<section id="history-export" class="history-export" aria-label="歷史與匯出"><h3>歷史／匯出 · 管理員</h3>
      <button type="button" id="history-toggle">${this._historyOpen ? "關閉歷史／匯出" : "開啟歷史／匯出"}</button>
      ${this._historyOpen ? `<p class="scope-note">查詢三個持久帳本（告警、確認、操作稽核鏈）的歷史；時間範圍、規則與 policy scope 過濾。匯出內容含 sha256、位元組可重現；分頁游標為 float-safe keyset（不使用邊界浮點差）。選定 scope 過濾時只傳回該 scope 的政策操作紀錄。</p>
      <label>開始（UTC ISO）<input id="history-start" type="text" value="${this._escape(filters.start)}" placeholder="2026-12-13T00:00:00+00:00"></label>
      <label>結束（UTC ISO）<input id="history-end" type="text" value="${this._escape(filters.end)}" placeholder="2026-12-13T23:59:59+00:00"></label>
      <label>規則 ID<input id="history-rule" type="text" value="${this._escape(filters.rule_id)}" placeholder="選填"></label>
      <label>Policy scope<select id="history-scope"><option value=""${filters.scope === "" ? " selected" : ""}>全部</option><option value="rule"${filters.scope === "rule" ? " selected" : ""}>rule</option><option value="device"${filters.scope === "device" ? " selected" : ""}>device</option><option value="incident"${filters.scope === "incident" ? " selected" : ""}>incident</option></select></label>
      <div class="rule-actions">
        <button type="button" id="history-query" ${busy ? "disabled" : ""}>查詢</button>
        <label>格式<select id="history-format"><option value="json"${this._historyExportFormat === "json" ? " selected" : ""}>JSON</option><option value="csv"${this._historyExportFormat === "csv" ? " selected" : ""}>CSV</option></select></label>
        <button type="button" id="history-export" ${exportBusy ? "disabled" : ""}>匯出</button>
      </div>
      ${this._historyError ? `<p role="alert">${this._alertText(this._historyError)}</p>` : ""}
      ${result && !result.available ? `<p role="alert">歷史資料無法使用（${this._alertText(result.error, 32)}），請重試。</p>` : ""}
      ${this._historyExportError ? `<p role="alert">${this._alertText(this._historyExportError)}</p>` : ""}
      ${result && result.available ? `<p role="status">比對 ${result.total_matched} 筆；本頁 ${result.records.length} 筆${result.next_cursor ? "（還有下一頁）" : ""}。</p>
      <ul class="history-list">${result.records.map(record => `<li>${this._historyRecordLine(record)}</li>`).join("") || "<li>無紀錄</li>"}</ul>
      ${result.next_cursor ? `<div class="rule-actions"><button type="button" id="history-next" ${busy ? "disabled" : ""}>下一頁</button></div>` : ""}` : ""}
      ${busy && !result ? `<p role="status">歷史載入中…</p>` : ""}
      ${this._historyExport ? `<p role="status">匯出 sha256 ${this._alertText(this._historyExport.sha256, 64)} · ${this._historyExport.byte_length} bytes · ${this._historyExport.record_count} 筆 · ${this._historyExport.verified ? "用戶端已驗證" : "未用戶端校驗（安全內容庫不可用）；以伺服器 sha256 為準"}</p>
      <div class="rule-actions"><button type="button" id="history-download">下載 ${this._alertText(this._historyExport.filename, 64)}</button></div>` : ""}` : ""}
    </section>`;
  }

  _readHistoryFilters() {
    const read = id => {
      const control = this.shadowRoot.querySelector(`#${id}`);
      const value = control?.value;
      return typeof value === "string" ? value.trim() : "";
    };
    this._historyFilters = { start: read("history-start"), end: read("history-end"), rule_id: read("history-rule"), scope: read("history-scope") };
  }

  async _loadHistory(reset = true) {
    if (!this._canOperate() || this._historyRead) return;
    const owner = this._operationOwner();
    this._historyRead = owner;
    if (reset) { this._historyPendingCursor = null; this._historyExport = null; }
    try {
      const payload = { type: "uninus_device_monitor/history", limit: 100 };
      const filters = this._historyFilters;
      if (filters.start) payload.start = filters.start;
      if (filters.end) payload.end = filters.end;
      if (filters.rule_id) payload.rule_id = filters.rule_id;
      if (filters.scope) payload.scope = filters.scope;
      if (!reset && this._historyPendingCursor) payload.cursor = this._historyPendingCursor;
      const result = await this._hass.callWS(payload);
      if (!this._ownsOperation(owner) || this._historyRead !== owner) return;
      this._historyResult = this._validateHistory(result);
      this._historyPendingCursor = this._historyResult.next_cursor;
      this._historyError = null;
    } catch (error) {
      if (!this._ownsOperation(owner) || this._historyRead !== owner) return;
      const value = error?.error ?? error;
      const mapped = this._operationError(error);
      if (mapped.kind === "denied") { this._denyOperations(mapped.message); return; }
      this._historyResult = null;
      this._historyPendingCursor = null;
      this._historyError = value?.code === "validation_error" ? "歷史查詢格式無效；未送出。" : "歷史資料無法使用，請重試。";
    } finally {
      if (this._historyRead === owner && this._ownsOperation(owner)) {
        this._historyRead = null;
        this._render(true);
      }
    }
  }

  async _exportHistory() {
    if (!this._canOperate() || this._historyExportRead) return;
    const owner = this._operationOwner();
    this._historyExportRead = owner;
    this._historyExportError = null;
    try {
      const payload = { type: "uninus_device_monitor/export", format: this._historyExportFormat };
      const filters = this._historyFilters;
      if (filters.start) payload.start = filters.start;
      if (filters.end) payload.end = filters.end;
      if (filters.rule_id) payload.rule_id = filters.rule_id;
      if (filters.scope) payload.scope = filters.scope;
      const result = await this._hass.callWS(payload);
      if (!this._ownsOperation(owner) || this._historyExportRead !== owner) return;
      const checked = this._validateExport(result);
      if (!checked.available) {
        this._historyExport = null;
        this._historyExportError = "匯出資料無法使用，請重試。";
        return;
      }
      // Reproducible bytes carry a server sha256; verify it client-side
      // whenever WebCrypto is available (secure context). A mismatch fails
      // closed — unverified bytes are never offered for download.
      let verified = false;
      const subtle = globalThis.crypto?.subtle;
      if (subtle) {
        const digest = await subtle.digest("SHA-256", new TextEncoder().encode(checked.content));
        if (!this._ownsOperation(owner) || this._historyExportRead !== owner) return;
        verified = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("") === checked.sha256;
        if (!verified) {
          this._historyExport = null;
          this._historyExportError = "匯出校驗失敗；未下載。";
          return;
        }
      }
      this._historyExport = { ...checked, verified };
    } catch (error) {
      if (!this._ownsOperation(owner) || this._historyExportRead !== owner) return;
      const value = error?.error ?? error;
      const mapped = this._operationError(error);
      if (mapped.kind === "denied") { this._denyOperations(mapped.message); return; }
      this._historyExport = null;
      this._historyExportError = value?.code === "validation_error" ? "匯出請求格式無效；未送出。" : "匯出失敗，請重試。";
    } finally {
      if (this._historyExportRead === owner && this._ownsOperation(owner)) {
        this._historyExportRead = null;
        this._render(true);
      }
    }
  }

  _downloadHistory() {
    const exportResult = this._historyExport;
    if (!this._canOperate() || !exportResult) return;
    const mime = exportResult.format === "json" ? "application/json" : "text/csv;charset=utf-8";
    const url = URL.createObjectURL(new Blob([exportResult.content], { type: mime }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = exportResult.filename;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  _toggleHistory() {
    this._historyOpen = !this._historyOpen;
    if (this._historyOpen && !this._historyResult && !this._historyRead) this._loadHistory(true);
    this._render(true);
  }

  _newOperationRequest() {
    const bytes = new Uint8Array(16);
    globalThis.crypto.getRandomValues(bytes);
    return Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
  }

  async _changeRuleNotifications(ruleId) {
    const snapshot = this._ruleNotificationsSnapshot;
    if (!this._canOperate() || this._operationsFlight || this._alertWriting || !snapshot
      || snapshot.source_revision !== this._alertSnapshot?.revision || !this._alertSnapshot.rules.some(rule => rule.id === ruleId)) return;
    let request;
    try { request = this._newOperationRequest(); }
    catch (_error) { this._ruleNotificationsError = "無法安全產生請求識別碼；未送出。"; this._render(true); return; }
    const paused = snapshot.policies.some(policy => policy.scope === "rule" && policy.target_id === ruleId);
    const owner = { ...this._operationOwner(), rule: ruleId, request, revision: snapshot.revision, sourceRevision: snapshot.source_revision,
      action: paused ? "clear_suppression" : "set_suppression" };
    this._operationsFlight = this._operationsPending = owner;
    this._ruleNotificationsRead = null;
    owner.timeout = setTimeout(() => {
      if (!this._ownsOperation(owner) || this._operationsPending !== owner) return;
      owner.timeout = null;
      this._ruleNotificationsSnapshot = null;
      this._ruleNotificationsError = "通知暫停等待逾時；後端仍可能完成。不會自動重送。";
      this._render(true);
    }, 10000);
    owner.timeout?.unref?.();
    this._render(true);
    try {
      const result = await this._hass.callWS({ type: "call_service", domain: "uninus_device_monitor", service: paused ? "resume_rule_notifications" : "pause_rule_notifications",
        service_data: { rule_id: ruleId, expected_source_revision: owner.sourceRevision, expected_revision: owner.revision, request_id: request }, return_response: true });
      if (!this._ownsOperation(owner) || this._operationsPending !== owner) return;
      const response = result?.response, operation = response?.operation;
      const checked = this._validateRuleNotifications(response?.snapshot);
      const durable = checked.audit.find(row => row.request_id === request);
      if (!result.context || Object.keys(result).sort().join() !== "context,response" || result.context.user_id !== owner.user
        || typeof result.context.id !== "string" || result.context.id.length < 1 || result.context.id.length > 64
        || Object.keys(result.context).sort().join() !== "id,parent_id,user_id"
        || !(result.context.parent_id === null || typeof result.context.parent_id === "string" && result.context.parent_id.length <= 64)
        || Object.keys(response).sort().join() !== "operation,replayed,snapshot" || typeof response.replayed !== "boolean"
        || !durable || !operation || Object.keys(operation).length !== Object.keys(durable).length
        || !Object.keys(durable).every(key => JSON.stringify(operation[key]) === JSON.stringify(durable[key]))
        || operation.actor_user_id !== owner.user || operation.action !== owner.action || operation.target.target_id !== ruleId
        || operation.expected_revision !== owner.revision || operation.revision !== owner.revision + 1
        || operation.action === "set_suppression" && (operation.parameters.duration_seconds !== snapshot.default_duration_seconds
          || !(operation.parameters.ttl_source === undefined
            || ["entry_option", "default"].includes(operation.parameters.ttl_source)))
        || !response.replayed && checked.revision !== operation.revision) throw new Error("Unconfirmed rule notification operation");
      this._acceptRuleNotifications(checked);
      this._ruleNotificationsError = null;
    } catch (error) {
      if (!this._ownsOperation(owner) || this._operationsPending !== owner) return;
      const mapped = this._operationError(error);
      if (mapped.kind === "denied") { this._denyOperations(mapped.message); return; }
      this._ruleNotificationsSnapshot = null;
      this._ruleNotificationsError = mapped.kind === "conflict" ? "版本衝突：請檢查重讀狀態後再操作；不會自動重送。" : "通知暫停未確認儲存；請重讀。";
      if (mapped.kind === "conflict") {
        // The dispatched promise has settled. Release only our flight for the
        // read; no second write is generated and other owners remain gated.
        if (this._operationsFlight === owner) this._operationsFlight = null;
        await this._loadRuleNotifications();
        if (this._ownsOperation(owner)) this._ruleNotificationsError = "版本衝突：已重讀；請檢查後再次操作，不會自動重送。";
      }
    } finally {
      clearTimeout(owner.timeout);
      owner.timeout = null;
      if (this._operationsFlight === owner) this._operationsFlight = null;
      if (this._operationsPending === owner) this._operationsPending = null;
      if (this._canOperate()) this._render(true);
    }
  }

  _operationAlertContent(alert) {
    const projected = this._operationsSnapshot?.alerts?.find(item => item.id === alert.id);
    if (!projected) return "";
    const closure = this._ruleNotificationsSnapshot?.closures?.[projected.id] ?? null;
    const label = projected.condition_status === "resolved" ? "已解除"
      : projected.acknowledgement ? "已確認（條件仍作用中）" : "待確認";
    const ack = projected.acknowledgement;
    const candidate = this._closeCandidate?.incident === projected.id ? this._closeCandidate : null;
    const closable = projected.condition_status === "active" && projected.reason === "condition_met"
      && !closure && !candidate && this._closeFeedReady();
    const pendingAction = this._operationsPending?.incident === projected.id
      ? this._operationsPending?.action ?? "acknowledge" : null;
    return `<p>${label}${ack ? ` · ${this._alertText(ack.actor_user_id)} · ${this._alertText(ack.acknowledged_at)}` : ""}</p>`
      + (closure ? `<p>已手動結案 · ${this._alertText(closure.actor_user_id)} · ${this._alertText(closure.closed_at)} · 原因 ${this._alertText(closure.reason, 240)}</p>` : "")
      + (projected.status === "active" ? `<div class="rule-actions"><button id="ack-${projected.id}" type="button" data-ack-id="${projected.id}" ${this._operationsFlight ? "disabled" : ""}>${pendingAction === "acknowledge" ? "確認中…" : "確認告警"}</button></div>` : "")
      + (candidate
        ? `<p>結案原因（必填，1..240 字元；保留於稽核歷史，結案不會發送通知）：</p><input id="close-reason" type="text" value="${this._escape(candidate.draft ?? "")}"><div class="rule-actions"><button id="confirm-close" type="button" ${this._operationsFlight ? "disabled" : ""}>確定結案</button><button id="cancel-close" type="button" ${this._operationsFlight ? "disabled" : ""}>取消結案</button></div>`
        : closable
          ? `<div class="rule-actions"><button id="close-${projected.id}" type="button" data-close-id="${projected.id}" ${this._operationsFlight ? "disabled" : ""}>${pendingAction === "close_alert" ? "結案中…" : "手動結案"}</button></div>`
          : "");
  }

  _closeFeedReady() {
    const snapshot = this._ruleNotificationsSnapshot;
    return Boolean(snapshot && snapshot.source_revision === this._alertSnapshot?.revision);
  }

  _openCloseCandidate(incident) {
    const projected = this._operationsSnapshot?.alerts?.find(item => item.id === incident);
    const closure = this._ruleNotificationsSnapshot?.closures?.[incident];
    if (!this._canOperate() || this._operationsFlight || !projected
      || projected.condition_status !== "active" || projected.reason !== "condition_met"
      || closure || !this._closeFeedReady()) return;
    this._closeCandidate = { incident, draft: "" };
    this._render(true);
  }

  _confirmClose() {
    const candidate = this._closeCandidate;
    if (!candidate || this._operationsFlight) return;
    const input = this.shadowRoot.querySelector("#close-reason");
    const reason = input?.value ?? "";
    if (!reason.trim() || Array.from(reason).length > 240) {
      this._operationsError = "請輸入結案原因（必填，1..240 字元）。";
      this._render(true);
      return;
    }
    this._closeAlert(candidate.incident, reason);
  }

  _validateAcknowledgement(result, owner) {
    const exact = (value, keys) => value !== null && typeof value === "object" && !Array.isArray(value)
      && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
    const fail = () => { throw new Error("Unconfirmed acknowledgement"); };
    if (!exact(result, ["context", "response"]) || !exact(result.context, ["id", "parent_id", "user_id"])
      || result.context.user_id !== owner.user || typeof result.context.id !== "string" || !result.context.id.length || result.context.id.length > 64
      || !(result.context.parent_id === null || typeof result.context.parent_id === "string" && result.context.parent_id.length <= 64)
      || !exact(result.response, ["operation", "snapshot", "replayed"]) || typeof result.response.replayed !== "boolean") fail();
    const { operation, snapshot, replayed } = result.response;
    const accepted = this._validateOperations(snapshot);
    const durable = accepted.audit.find(entry => entry.request_id === owner.request);
    if (!exact(operation, ["request_id", "alert_id", "actor_user_id", "action", "expected_revision", "revision", "occurred_at", "outcome"])
      || !durable || !Object.keys(durable).every(key => operation[key] === durable[key])
      || operation.request_id !== owner.request || operation.alert_id !== owner.incident || operation.actor_user_id !== owner.user
      || operation.expected_revision !== owner.revision || operation.revision !== owner.revision + 1
      || accepted.revision < operation.revision || !replayed && accepted.revision !== operation.revision) fail();
    const alert = accepted.alerts.find(item => item.id === owner.incident);
    if ((!alert && !replayed) || alert && !alert.acknowledgement) fail();
    return accepted;
  }

  async _acknowledgeAlert(incident) {
    if (!this._canOperate() || this._operationsFlight || !this._operationsSnapshot
      || !this._operationsSnapshot.alerts.some(alert => alert.id === incident && alert.status === "active")) return;
    let request;
    try {
      request = this._newOperationRequest();
    } catch (_error) {
      this._operationsError = "無法安全產生請求識別碼；未送出確認。";
      this._render(true);
      return;
    }
    const owner = { ...this._operationOwner(), incident, request, revision: this._operationsSnapshot.revision };
    this._operationsPending = owner;
    this._operationsFlight = owner;
    this._operationsRead = null;
    owner.timeout = setTimeout(() => {
      if (!this._ownsOperation(owner) || this._operationsPending !== owner || this._operationsFlight !== owner) return;
      owner.timeout = null;
      this._operationsSnapshot = null;
      this._operationsError = "確認等待逾時；後端仍可能完成，請重讀。不會自動重送。";
      this._render(true);
    }, 10000);
    owner.timeout?.unref?.();
    this._render(true);
    try {
      const result = await this._hass.callWS({ type: "call_service", domain: "uninus_device_monitor", service: "acknowledge_alert",
        service_data: { alert_id: incident, expected_revision: owner.revision, request_id: request }, return_response: true });
      if (!this._ownsOperation(owner) || this._operationsPending !== owner) return;
      this._acceptOperations(this._validateAcknowledgement(result, owner));
      this._operationsError = null;
    } catch (error) {
      if (!this._ownsOperation(owner) || this._operationsPending !== owner) return;
      const mapped = this._operationError(error);
      if (mapped.kind === "denied") { this._denyOperations(mapped.message); return; }
      this._operationsSnapshot = null;
      this._operationsError = mapped.message;
      if (mapped.kind === "conflict") {
        await this._loadOperations();
        if (this._ownsOperation(owner)) this._operationsError = mapped.message;
      }
    } finally {
      clearTimeout(owner.timeout);
      owner.timeout = null;
      if (this._operationsFlight === owner) this._operationsFlight = null;
      if (this._operationsPending === owner) this._operationsPending = null;
      if (this._canOperate()) this._render(true);
      if (this._ownsOperation(owner) && !this._operationsRead) this._scheduleOperationsPoll();
    }
  }

  _validateClose(result, owner) {
    const exact = (value, keys) => value !== null && typeof value === "object" && !Array.isArray(value)
      && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
    const fail = () => { throw new Error("Unconfirmed manual close"); };
    if (!exact(result, ["context", "response"]) || !exact(result.context, ["id", "parent_id", "user_id"])
      || result.context.user_id !== owner.user || typeof result.context.id !== "string" || !result.context.id.length || result.context.id.length > 64
      || !(result.context.parent_id === null || typeof result.context.parent_id === "string" && result.context.parent_id.length <= 64)
      || !exact(result.response, ["operation", "snapshot", "replayed"]) || typeof result.response.replayed !== "boolean") fail();
    const { operation, snapshot, replayed } = result.response;
    const accepted = this._validateRuleNotifications(snapshot);
    const durable = accepted.audit.find(row => row.request_id === owner.request);
    if (!durable || !operation || Object.keys(operation).length !== Object.keys(durable).length
      || !Object.keys(durable).every(key => JSON.stringify(operation[key]) === JSON.stringify(durable[key]))
      || operation.request_id !== owner.request || operation.action !== "close_alert"
      || operation.actor_user_id !== owner.user
      || operation.target.scope !== "incident" || operation.target.target_id !== owner.incident
      || operation.parameters.confirm_condition_active !== true || operation.parameters.reason !== owner.reason
      || operation.expected_revision !== owner.revision || operation.revision !== owner.revision + 1
      || !replayed && accepted.revision !== operation.revision) fail();
    const closure = accepted.closures[owner.incident];
    if (!closure) fail();
    // First closure metadata wins: a fresh already_closed receipt keeps the
    // original actor/request, while a fresh closed receipt must be this card's.
    if (!replayed && operation.outcome === "closed"
      && (closure.actor_user_id !== owner.user || closure.request_id !== owner.request)) fail();
    return accepted;
  }

  async _closeAlert(incident, reason) {
    const snapshot = this._ruleNotificationsSnapshot;
    if (!this._canOperate() || this._operationsFlight || !snapshot || !this._operationsSnapshot
      || !this._closeFeedReady()
      || typeof reason !== "string" || !reason.trim() || Array.from(reason).length > 240
      || !this._operationsSnapshot.alerts.some(alert => alert.id === incident
        && alert.condition_status === "active" && alert.reason === "condition_met"
        && !snapshot.closures?.[incident])) return;
    let request;
    try {
      request = this._newOperationRequest();
    } catch (_error) {
      this._operationsError = "無法安全產生請求識別碼；未送出結案。";
      this._render(true);
      return;
    }
    const owner = { ...this._operationOwner(), incident, request, revision: snapshot.revision,
      reason, action: "close_alert" };
    this._operationsPending = owner;
    this._operationsFlight = owner;
    this._operationsRead = null;
    owner.timeout = setTimeout(() => {
      if (!this._ownsOperation(owner) || this._operationsPending !== owner || this._operationsFlight !== owner) return;
      owner.timeout = null;
      this._ruleNotificationsSnapshot = null;
      this._operationsError = "結案等待逾時；後端仍可能完成，請重讀。不會自動重送。";
      this._render(true);
    }, 10000);
    owner.timeout?.unref?.();
    this._render(true);
    try {
      const result = await this._hass.callWS({ type: "call_service", domain: "uninus_device_monitor", service: "close_alert",
        service_data: { alert_id: incident, confirm_condition_active: true, reason,
          expected_revision: owner.revision, request_id: request }, return_response: true });
      if (!this._ownsOperation(owner) || this._operationsPending !== owner) return;
      this._acceptRuleNotifications(this._validateClose(result, owner));
      this._closeCandidate = null;
      this._operationsError = null;
    } catch (error) {
      if (!this._ownsOperation(owner) || this._operationsPending !== owner) return;
      const mapped = this._operationError(error);
      if (mapped.kind === "denied") { this._denyOperations(mapped.message); return; }
      this._closeCandidate = null;
      this._ruleNotificationsSnapshot = null;
      this._operationsError = mapped.kind === "conflict"
        ? "版本衝突：請重讀通知暫停資料後再結案；不會自動重送。" : "結案未確認儲存；請重讀。";
      if (mapped.kind === "conflict") {
        await this._loadRuleNotifications();
        if (this._ownsOperation(owner)) this._operationsError = "版本衝突：已重讀；請檢查後再次操作，不會自動重送。";
      }
    } finally {
      clearTimeout(owner.timeout);
      owner.timeout = null;
      if (this._operationsFlight === owner) this._operationsFlight = null;
      if (this._operationsPending === owner) this._operationsPending = null;
      if (this._canOperate()) this._render(true);
    }
  }

  _scheduleAlertPoll() {
    clearTimeout(this._alertTimer);
    this._alertTimer = null;
    if (!this._canAlert()) return;
    const epoch = this._authorityEpoch;
    const sequence = this._alertSequence;
    this._alertTimer = setTimeout(() => {
      if (sequence !== this._alertSequence || !this._ownsAuthority(epoch) || !this._canAlert()) return;
      this._alertTimer = null;
      this._loadAlerting();
    }, 30000);
    this._alertTimer?.unref?.();
  }

  _staticJSON(value, maxBytes = 16384, maxNodes = 512, staticOnly = true) {
    let nodes = 0;
    const visit = (item, depth) => {
      if (++nodes > maxNodes || depth > 8) throw new Error("JSON 過深或節點過多。");
      if (item === null || typeof item === "boolean") return;
      if (typeof item === "number" && Number.isFinite(item)) return;
      if (typeof item === "string" && (!staticOnly || !["{{", "{%", "{#"].some(token => item.includes(token)))) return;
      if (Array.isArray(item)) { item.forEach(child => visit(child, depth + 1)); return; }
      if (item && typeof item === "object" && Object.getPrototypeOf(item) === Object.prototype) {
        for (const [key, child] of Object.entries(item)) { visit(key, depth + 1); visit(child, depth + 1); }
        return;
      }
      throw new Error("僅接受有限數值的靜態 JSON，不支援 Jinja 模板。");
    };
    visit(value, 0);
    if (new TextEncoder().encode(JSON.stringify(value)).length > maxBytes) throw new Error("JSON 超過大小限制。");
    return value;
  }

  _checkedAction(value) {
    if (value === null) return null;
    if (!value || typeof value !== "object" || Array.isArray(value)
      || !Object.keys(value).every(key => ["service", "target", "data"].includes(key))
      || typeof value.service !== "string" || !/^[a-z_][a-z0-9_]*\.[a-z0-9_]+$/.test(value.service)) throw new Error("服務格式無效。");
    const target = Object.hasOwn(value, "target") ? value.target : {}, data = value.data;
    if (!target || typeof target !== "object" || Array.isArray(target) || !data || typeof data !== "object" || Array.isArray(data)
      || Object.keys(target).some(key => Object.hasOwn(data, key))) throw new Error("Target / Data 須為 JSON 物件且不可有重複欄位。");
    return this._staticJSON({ service: value.service, target, data });
  }

  async _loadActionServices() {
    if (!this._canAlert() || this._actionServicesRead) return;
    const owner = { epoch: this._authorityEpoch };
    this._actionServicesRead = owner;
    try {
      const result = await this._hass.callWS({ type: "uninus_device_monitor/action_services" });
      if (!this._ownsAuthority(owner.epoch) || !this._canAlert() || this._actionServicesRead !== owner) return;
      if (!this._exact(result, ["services"]) || !Array.isArray(result.services) || result.services.length > 5000
        || new Set(result.services.map(row => row?.service)).size !== result.services.length
        || !result.services.every(row => this._exact(row, ["service", "name", "description", "fields", "target", "schema_checked", "supports_response"])
          && typeof row.service === "string" && /^[a-z_][a-z0-9_]*\.[a-z0-9_]+$/.test(row.service)
          && typeof row.name === "string" && row.name.length <= 512 && typeof row.description === "string" && row.description.length <= 8192
          && row.fields !== null && typeof row.fields === "object" && !Array.isArray(row.fields)
          && (row.target === null || typeof row.target === "object" && !Array.isArray(row.target))
          && typeof row.schema_checked === "boolean" && ["none", "optional", "only"].includes(row.supports_response))) throw new Error("Invalid service catalog");
      for (const row of result.services) this._staticJSON({ fields: row.fields, target: row.target }, 65536, 4096, false);
      this._actionServices = JSON.parse(JSON.stringify(result.services));
      this._actionServicesError = null;
    } catch (error) {
      if (!this._ownsAuthority(owner.epoch) || this._actionServicesRead !== owner) return;
      const mapped = this._operationError(error);
      if (mapped.kind === "denied") { this._denyOperations(mapped.message); return; }
      this._actionServices = null;
      this._actionServicesError = "無法讀取註冊服務；不會執行動作。請重新讀取。";
    } finally {
      if (this._actionServicesRead === owner) this._actionServicesRead = null;
      if (this._ownsAuthority(owner.epoch)) this._render(true);
    }
  }

  _actionEditor() {
    const draft = this._ruleDraft;
    if (!draft?.action_opt_in) return "";
    const native = customElements.get("ha-service-picker") && customElements.get("ha-service-control");
    const meta = this._actionServices?.find(row => row.service === draft.service);
    return `<div class="action-editor"><p>警告：非通知服務可能操作實際設備。探索、驗證及儲存不會執行服務；不提供 Test / Run。</p>
      ${this._actionServicesError ? `<p role="alert">${this._escape(this._actionServicesError)}</p><button type="button" id="retry-action-services">重讀服務</button>` : ''}
      <p id="action-metadata">${meta ? `${this._escape(meta.name)} · ${this._escape(meta.description)} · ${meta.schema_checked ? '有原生結構驗證' : '服務沒有註冊 schema；結構未檢查'} · response: ${meta.supports_response}` : '請選擇目前已註冊的服務。'}。動態條件與實際執行結果不由此預覽保證；儲存的是管理員授權委派。</p>
      ${native ? '<ha-service-picker id="rule-service-picker"></ha-service-picker><ha-service-control id="rule-service-control" hide-picker></ha-service-control>' : `<p>原生 HA 服務控制項尚未載入；使用靜態 JSON 編輯 Target / Data（單一來源）。</p><label>註冊服務<select id="rule-service" data-rule-field="service"><option value="">請選擇服務</option>${(this._actionServices ?? []).map(row => `<option value="${this._escape(row.service)}" ${row.service === draft.service ? 'selected' : ''}>${this._escape(row.name || row.service)} · ${this._escape(row.service)}</option>`).join('')}</select></label><label>Target JSON<textarea id="rule-action-target" data-rule-field="target_json">${this._escape(draft.target_json ?? '{}')}</textarea></label><label>Data JSON<textarea id="rule-action-data" data-rule-field="data_json">${this._escape(draft.data_json ?? '{}')}</textarea></label>`}</div>`;
  }

  _acceptAlertSnapshot(snapshot) {
    const record = value => value !== null && typeof value === "object" && !Array.isArray(value);
    const text = (value, max) => typeof value === "string" && Array.from(value).length > 0 && Array.from(value).length <= max;
    const plainText = (value, max) => text(value, max) && value.trim().length > 0
      && !/[\u0000-\u001f]/.test(value) && !["{{", "{%", "://"].some(token => value.includes(token));
    const v2 = snapshot?.schema_version === 2;
    const ruleKeys = ["id", "name", "entity_id", "enabled", "operator", "threshold", "minimum", "maximum", "duration_seconds", "cooldown_seconds", "severity", "action", ...(v2 ? ["monitored_key"] : [])];
    // Pre-B2 backends serve rules without notify_on_recovery; both shapes are valid.
    const ruleKeysV2 = v2 ? [...ruleKeys, "notify_on_recovery"] : null;
    const number = value => typeof value === "number" && Number.isFinite(value);
    const seconds = (value, max) => Number.isInteger(value) && value >= 0 && value <= max;
    const action = value => { try { if (v2) { this._checkedAction(value); return true; } } catch (_error) { return false; } return value === null || record(value) && value.service === "persistent_notification.create"
      && Object.keys(value).every(key => ["service", "data"].includes(key)) && record(value.data)
      && Object.keys(value.data).every(key => ["message", "title"].includes(key))
      && plainText(value.data.message, 1000) && (!Object.hasOwn(value.data, "title") || plainText(value.data.title, 120)); };
    const rule = value => record(value)
      && ((Object.keys(value).length === ruleKeys.length && ruleKeys.every(key => Object.hasOwn(value, key)))
        || (ruleKeysV2 !== null && Object.keys(value).length === ruleKeysV2.length && ruleKeysV2.every(key => Object.hasOwn(value, key))))
      && typeof value.id === "string" && /^[a-z0-9_-]{1,64}$/.test(value.id)
      && plainText(value.name, 120) && text(value.entity_id, 255) && /^[a-z_][a-z0-9_]*\.[a-z0-9_]+$/.test(value.entity_id)
      && typeof value.enabled === "boolean" && ["above", "below", "range"].includes(value.operator)
      && (value.operator === "range" ? value.threshold === null && number(value.minimum) && number(value.maximum) && value.minimum < value.maximum : number(value.threshold) && value.minimum === null && value.maximum === null)
      && seconds(value.duration_seconds, 86400) && seconds(value.cooldown_seconds, 604800)
      && ["warning", "critical"].includes(value.severity) && action(value.action)
      && (value.notify_on_recovery === undefined || typeof value.notify_on_recovery === "boolean")
      && (!v2 || value.monitored_key === null || text(value.monitored_key, 512));
    const alert = value => record(value) && text(value.id, 128) && text(value.rule_id, 64)
      && text(value.entity_id, 256) && text(value.name, 120) && ["warning", "critical"].includes(value.severity)
      && ["active", "resolved"].includes(value.status) && text(value.opened_at, 64) && text(value.updated_at, 64)
      && (value.resolved_at === null || text(value.resolved_at, 64)) && (value.value === null || number(value.value))
      && text(value.reason, 128) && ["none", "suppressed", "pending", "succeeded", "failed", "interrupted"].includes(value.action_status)
      && (value.recovery_action_status === undefined || ["none", "suppressed", "pending", "succeeded", "failed", "interrupted"].includes(value.recovery_action_status));
    if (!record(snapshot) || ![1, 2].includes(snapshot.schema_version) || !Number.isSafeInteger(snapshot.revision)
      || snapshot.revision < 0 || snapshot.available !== true || snapshot.error !== null
      || !Array.isArray(snapshot.rules) || snapshot.rules.length > 100 || !snapshot.rules.every(rule)
      || new Set(snapshot.rules.map(value => value.id)).size !== snapshot.rules.length
      || !Array.isArray(snapshot.alerts) || snapshot.alerts.length > 500 || !snapshot.alerts.every(alert)
      || (v2 ? !this._exact(snapshot, ["schema_version", "revision", "rules", "alerts", "available", "error", "action_mode", "authorized_rule_ids"])
        || snapshot.action_mode !== "registered_services" || !Array.isArray(snapshot.authorized_rule_ids)
        || snapshot.authorized_rule_ids.length > 100 || new Set(snapshot.authorized_rule_ids).size !== snapshot.authorized_rule_ids.length
        || !snapshot.authorized_rule_ids.every(id => snapshot.rules.some(rule => rule.id === id))
        : !Array.isArray(snapshot.allowed_actions) || snapshot.allowed_actions.length > 16 || !snapshot.allowed_actions.every(value => text(value, 128)))) {
      throw new Error("Invalid alerting snapshot");
    }
    // Configuration-only revision: equal revisions can carry newer alert telemetry.
    if (this._alertSnapshot && snapshot.revision < this._alertSnapshot.revision) return;
    this._alertSnapshot = snapshot;
    this._rememberResolved(snapshot.alerts);
    if (this._operationsSnapshot) {
      if (this._operationsSnapshot.source_revision < snapshot.revision) {
        this._operationsSnapshot = null;
        this._operationsError = "確認資料需重讀，暫不可操作。";
      } else this._applyTerminalConditions(this._operationsSnapshot);
    }
  }

  _alertText(value, limit = 256) {
    return this._escape(typeof value === "string" || typeof value === "number" ? Array.from(String(value)).slice(0, limit).join("") : "—");
  }

  _alertingContent() {
    if (!this._canAlert()) return "";
    const snapshot = this._alertSnapshot;
    return `<section id="alerting" class="alerting" aria-label="管理員持久告警"><h3>持久告警 · 管理員</h3>
      <p class="scope-note">後端持久規則與告警紀錄，與即時設備健康狀態分開。<span class="help" tabindex="0">?<span class="help-tip" role="tooltip">確認不代表條件恢復。暫停僅影響此規則未來新告警的通知，已送出的通知不會撤回；既存作用中告警不會重複通知。管理員可手動結案作用中事件：結案後不再升級、保留稽核歷史；新觸發會另開新事件；結案不會發送通知。</span></span></p>
      ${this._alertError ? `<p role="alert">${this._alertText(this._alertError)}</p>` : ""}
      ${this._operationsError ? `<p role="alert">${this._alertText(this._operationsError)}</p><button type="button" id="retry-operations">重讀確認資料</button>` : ""}
      ${this._alertNotice ? `<p role="status">${this._alertText(this._alertNotice)}</p>` : ""}
      ${!snapshot ? `<p role="status">告警資料${this._alertError ? "無法使用" : "載入中"}，不是空白健康清單。</p><button type="button" id="retry-alerting">重讀告警</button>` : `
      <p>已儲存版本 ${snapshot.revision}</p>
      <button type="button" id="new-rule" ${!this._canWriteRules() || !this._selectedRuleRows().length || this._alertWriting ? "disabled" : ""}>新增規則（預設停用）</button>
      ${snapshot.schema_version === 1 ? '<p>舊版後端：規則唯讀。需要 monitoring v2 / registered_services 新版後端才能新增或編輯設定。</p>' : ''}
      ${this._ruleEditor()}
      <h4>規則 (${snapshot.rules.length})</h4>
      ${this._ruleNotificationsHistory()}
      <ul class="rule-list">${snapshot.rules.map((rule, index) => `<li><strong>${this._alertText(rule.name, 120)}</strong> · ${this._alertText(rule.id, 64)} · ${this._alertText(rule.entity_id)} · ${!this._selectedRuleRows().some(row => row.key === rule.monitored_key && row.entity_id === rule.entity_id) ? '來源已暫停（未監控／身分待確認）；保留規則及歷史' : rule.enabled === true ? '啟用' : '停用'}<br>${this._alertText(rule.operator)} · 門檻 ${this._alertText(rule.threshold)} · 正常範圍 ${this._alertText(rule.minimum)}–${this._alertText(rule.maximum)} · 持續 ${this._alertText(rule.duration_seconds)} 秒 · 冷卻 ${this._alertText(rule.cooldown_seconds)} 秒 · ${this._alertText(rule.severity)}<br>${rule.action ? `服務 ${this._alertText(rule.action.service)} · ${snapshot.authorized_rule_ids?.includes(rule.id) ? '已儲存管理員授權委派（不代表實際設備執行成功）' : '尚無已儲存授權委派'} · ${this._alertText(rule.action.data?.message, 1000)} · ${this._alertText(rule.action.data?.title, 120)}${rule.notify_on_recovery === true ? ' · 恢復通知：開啟' : ' · 恢復通知：關閉'}` : "無通知動作（仍產生持久告警）"}${this._ruleNotificationsContent(rule)}<div class="rule-actions"><button id="edit-rule-${index}" type="button" data-rule-edit="${index}" ${!this._canWriteRules() || this._alertWriting ? "disabled" : ""}>編輯</button><button id="delete-rule-${index}" type="button" data-rule-delete="${index}" ${!this._canWriteRules() || this._alertWriting ? "disabled" : ""}>刪除</button></div></li>`).join("") || "<li>無規則</li>"}</ul>
      ${this._deleteCandidate ? `<p role="alert">確定刪除規則 ${this._alertText(this._deleteCandidate.id, 64)}？舊作用中告警將由後端解除。</p><button id="confirm-delete" type="button" ${this._alertWriting ? "disabled" : ""}>確定刪除</button><button id="cancel-delete" type="button" ${this._alertWriting ? "disabled" : ""}>取消刪除</button>` : ""}
      ${["active", "resolved"].map(status => `<h4>${status === "active" ? "作用中" : "已解除"}持久告警</h4><ul>${this._persistentAlerts().filter(alert => (alert.condition_status ?? alert.status) === status).map(alert => `<li>${this._alertText(alert.name, 120)} · ${this._alertText(alert.entity_id)} · ${this._alertText(alert.severity)} · 值 ${this._alertText(alert.value)}<br>紀錄 ${this._alertText(alert.id, 128)} · 規則 ${this._alertText(alert.rule_id, 64)}<br>開始 ${this._alertText(alert.opened_at)} · 更新 ${this._alertText(alert.updated_at)} · 解除 ${this._alertText(alert.resolved_at)}<br>原因 ${this._alertText(alert.reason)} · 通知結果 ${this._alertText(alert.action_status)}${alert.recovery_action_status === undefined ? "" : ` · 恢復通知結果 ${this._alertText(alert.recovery_action_status)}`}${this._operationAlertContent(alert)}</li>`).join("") || "<li>無紀錄</li>"}</ul>`).join("")}`}
    </section>`;
  }

  _resetRuleEditor() {
    this._ruleDraft = null;
    this._ruleRevision = null;
    this._editingRuleId = null;
    this._deleteCandidate = null;
    this._alertNotice = null;
  }

  _selectedRuleRows() {
    return this._monitoring?.confirmed ? this._monitoring.entities.filter(row => !row.missing && !row.tombstoned && !row.disabled) : [];
  }

  _canWriteRules() {
    return this._canAlert() && this._alertSnapshot?.schema_version === 2 && this._monitoring?.available === true
      && this._monitoring.confirmed && !this._scopeFlight && !this._alertFlight;
  }

  _newRule() {
    if (!this._canWriteRules() || this._alertWriting || !this._selectedRuleRows().length) return;
    this._ruleDraft = { id: "", name: "", entity_id: "", monitored_key: "", enabled: false, operator: "above", threshold: "", minimum: "", maximum: "", duration_seconds: "60", cooldown_seconds: "300", severity: "warning", action_opt_in: false, notify_on_recovery: false, service: "persistent_notification.create", target_json: "{}", data_json: JSON.stringify({ message: "", title: "" }) };
    this._ruleRevision = this._alertSnapshot.revision;
    this._editingRuleId = null;
    this._deleteCandidate = null;
    this._alertNotice = null;
    this._render();
    this._loadActionServices();
    this.shadowRoot.querySelector("#rule-id")?.focus();
  }

  _editRule(index) {
    if (!this._canWriteRules() || this._alertWriting) return;
    const rule = this._alertSnapshot.rules[index];
    if (!rule) return;
    this._ruleDraft = { id: rule.id, name: rule.name, entity_id: rule.entity_id, monitored_key: rule.monitored_key ?? "", enabled: rule.enabled, operator: rule.operator, threshold: rule.threshold ?? "", minimum: rule.minimum ?? "", maximum: rule.maximum ?? "", duration_seconds: rule.duration_seconds, cooldown_seconds: rule.cooldown_seconds, severity: rule.severity, action_opt_in: rule.action !== null, notify_on_recovery: rule.notify_on_recovery === true, service: rule.action?.service ?? "persistent_notification.create", target_json: JSON.stringify(rule.action?.target ?? {}, null, 2), data_json: JSON.stringify(rule.action?.data ?? { message: "" }, null, 2) };
    this._ruleRevision = this._alertSnapshot.revision;
    this._editingRuleId = rule.id;
    this._deleteCandidate = null;
    this._alertNotice = null;
    this._render();
    if (!this._actionServices && !this._actionServicesError) this._loadActionServices();
    this.shadowRoot.querySelector("#rule-name")?.focus();
  }

  _ruleEditor() {
    const draft = this._ruleDraft;
    if (!draft) return "";
    const input = (field, label, type = "text", limit = 120) => `<label>${label}<input id="rule-${field}" data-rule-field="${field}" type="${type}" ${field === "id" && this._editingRuleId ? "readonly" : ""} ${type === "text" ? "" : 'step="any"'} value="${this._escape(draft[field] ?? "")}"></label>`;
    return `<form id="rule-form"><fieldset ${this._alertWriting ? "disabled" : ""}><legend>規則編輯 · 版本 ${this._ruleRevision}</legend><div class="rule-fields">
      ${input("id", "規則 ID", "text", 64)}${input("name", "名稱")}
      <label>已選監控 Entity<select id="rule-monitored_key" data-rule-field="monitored_key"><option value="">請選擇目前監控 Entity</option>${this._selectedRuleRows().map(row => `<option value="${this._escape(row.key)}" ${draft.monitored_key === row.key ? 'selected' : ''}>${this._escape(row.name)} · ${this._escape(row.entity_id)}</option>`).join('')}</select></label>
      <label>比較方式<select id="rule-operator" data-rule-field="operator">${[["above", "高於（嚴格 >）"], ["below", "低於（嚴格 <）"], ["range", "超出含端點正常範圍（< 最小 或 > 最大）"]].map(([value, label]) => `<option value="${value}" ${draft.operator === value ? "selected" : ""}>${this._escape(label)}</option>`).join("")}</select></label>
      ${draft.operator === "range" ? input("minimum", "正常最小值", "number") + input("maximum", "正常最大值", "number") : input("threshold", "門檻", "number")}
      ${input("duration_seconds", "持續秒數（0–86400）", "number")}${input("cooldown_seconds", "冷卻秒數（0–604800）", "number")}
      <label>嚴重性<select id="rule-severity" data-rule-field="severity"><option value="warning" ${draft.severity === "warning" ? "selected" : ""}>warning</option><option value="critical" ${draft.severity === "critical" ? "selected" : ""}>critical</option></select></label>
      <label class="rule-check"><input id="rule-enabled" data-rule-field="enabled" type="checkbox" ${draft.enabled ? "checked" : ""}>啟用規則（停用仍會儲存）</label>
      <label class="rule-check"><input id="rule-action_opt_in" data-rule-field="action_opt_in" type="checkbox" ${draft.action_opt_in ? "checked" : ""}>選擇加入註冊 HA 服務動作（預設 persistent_notification.create）</label>
      <label class="rule-check"><input id="rule-notify_on_recovery" data-rule-field="notify_on_recovery" type="checkbox" ${draft.notify_on_recovery ? "checked" : ""}>恢復正常時發送通知（沿用相同服務動作；未選擇動作時無效）</label>
      ${this._actionEditor()}
      </div><button type="submit" id="save-rule">${this._alertWriting ? "儲存中…" : "儲存規則"}</button><button type="button" id="cancel-rule">取消編輯</button></fieldset></form>`;
  }

  async _saveRule() {
    if (!this._canWriteRules() || !this._ruleDraft || this._alertWriting) return;
    const draft = this._ruleDraft;
    const selected = this._selectedRuleRows().find(row => row.key === draft.monitored_key);
    if (!selected) { this._alertError = "請選擇目前監控的 Entity；舊規則來源已暫停。"; this._render(); return; }
    draft.entity_id = selected.entity_id;
    try {
      this._validateRuleDraft(draft);
    } catch (error) {
      this._alertNotice = null;
      this._alertError = `驗證失敗：${error.message}`;
      this._render();
      return;
    }
    const rule = { id: draft.id, name: draft.name, entity_id: draft.entity_id, enabled: draft.enabled, operator: draft.operator, threshold: draft.operator === "range" ? null : Number(draft.threshold), minimum: draft.operator === "range" ? Number(draft.minimum) : null, maximum: draft.operator === "range" ? Number(draft.maximum) : null, duration_seconds: Number(draft.duration_seconds), cooldown_seconds: Number(draft.cooldown_seconds), severity: draft.severity, action: draft.action_opt_in ? this._checkedAction({ service: draft.service, target: JSON.parse(draft.target_json), data: JSON.parse(draft.data_json) }) : null, notify_on_recovery: draft.notify_on_recovery === true };
    rule.monitored_key = selected.key;
    return this._mutateAlerting("save_rule", { rule }, this._ruleRevision);
  }

  async _mutateAlerting(command, fields, revision) {
    if (!this._canWriteRules() || this._alertWriting || this._operationsFlight) return;
    const flight = { epoch: this._authorityEpoch, monitoringRevision: this._monitoring.revision };
    this._alertFlight = flight;
    this._alertWriting = true;
    this._alertNotice = null;
    this._alertError = null;
    clearTimeout(this._alertTimer);
    this._alertTimer = null;
    const epoch = this._authorityEpoch;
    const sequence = ++this._alertSequence;
    this._render();
    try {
      if (command === "save_rule" && fields.rule.action !== null) {
        const validated = await this._hass.callWS({ type: "uninus_device_monitor/validate_action", action: fields.rule.action });
        if (sequence !== this._alertSequence || !this._ownsAuthority(epoch) || !this._canAlert()) return;
        if (!this._exact(validated, ["valid", "schema_checked"]) || validated.valid !== true || typeof validated.schema_checked !== "boolean") throw new Error("Unconfirmed validation");
      }
      if (!this._ownsAuthority(epoch) || !this._canAlert() || flight.monitoringRevision !== this._monitoring?.revision) throw new Error("Monitoring selection changed");
      const snapshot = await this._hass.callWS({ type: `uninus_device_monitor/${command}`, expected_revision: revision, ...fields });
      if (sequence !== this._alertSequence || !this._ownsAuthority(epoch) || !this._canAlert()) return;
      // Compare the complete persisted rule, independent of object key order.
      const equal = (left, right) => left === right || left !== null && right !== null
        && typeof left === "object" && typeof right === "object"
        && Object.keys(left).length === Object.keys(right).length
        && Object.keys(left).every(key => Object.hasOwn(right, key) && equal(left[key], right[key]));
      if (!snapshot || !Number.isSafeInteger(snapshot.revision) || snapshot.revision < revision
        || (snapshot.revision === revision && (command !== "save_rule"
          || !this._alertSnapshot.rules.some(rule => equal(rule, fields.rule))))
        || snapshot.revision < this._alertSnapshot.revision
        || !Array.isArray(snapshot.rules)
        || (command === "save_rule" ? !snapshot.rules.some(rule => equal(rule, fields.rule)) : snapshot.rules.some(rule => rule?.id === fields.rule_id))) {
        throw new Error("Mutation was not confirmed by durable snapshot");
      }
      this._acceptAlertSnapshot(snapshot);
      this._resetRuleEditor();
      this._alertNotice = "已持久儲存；下方為伺服器回傳資料。";
    } catch (error) {
      if (sequence !== this._alertSequence || !this._ownsAuthority(epoch) || !this._canAlert()) return;
      const mapped = this._operationError(error);
      if (mapped.kind === "denied") { this._denyOperations(mapped.message); return; }
      // Retain the operator's original draft and CAS on conflict/validation or
      // storage uncertainty. A fresh read cannot authorize that old draft.
      const code = error?.code ?? error?.error?.code;
      this._alertNotice = ["conflict", "revision_conflict"].includes(code)
        ? "版本衝突：草稿及原版本已保留。請取消後重讀並重新編輯；本次未確認儲存。"
        : ["catalog_expired", "selection_changed"].includes(code) ? "Entity 身分已變更；請人工重新確認，草稿不會自動改綁。"
          : code === "validation_error" ? "伺服器驗證失敗，草稿保留；本次未確認儲存。"
            : "儲存失敗，未確認持久儲存；草稿及原版本保留。";
    } finally {
      if (this._alertFlight === flight) this._alertFlight = null;
      if (sequence === this._alertSequence && this._ownsAuthority(epoch)) {
        this._alertWriting = false;
        this._render();
        if (this._alertSnapshot) this._loadAlerting();
        else this._scheduleAlertPoll();
      }
    }
  }

  _validateRuleDraft(draft) {
    const require = (condition, message) => { if (!condition) throw new Error(message); };
    const text = (value, max) => typeof value === "string" && value.trim().length > 0 && Array.from(value).length <= max
      && !/[\u0000-\u001f]/.test(value) && !value.includes("{{") && !value.includes("{%") && !value.includes("://");
    const numeric = value => (typeof value === "number" || typeof value === "string" && value.trim() !== "") && Number.isFinite(Number(value));
    const seconds = (value, max) => numeric(value) && Number.isInteger(Number(value)) && Number(value) >= 0 && Number(value) <= max;
    require(typeof draft.id === "string" && /^[a-z0-9_-]{1,64}$/.test(draft.id), "ID 須為 1–64 個小寫英數、底線或連字號。");
    require(!this._editingRuleId || draft.id === this._editingRuleId, "編輯時不可變更 ID。");
    require(text(draft.name, 120), "名稱須為 1–120 字。");
    require(typeof draft.entity_id === "string" && draft.entity_id.length <= 255 && /^[a-z_][a-z0-9_]*\.[a-z0-9_]+$/.test(draft.entity_id), "Entity ID 須為小寫 domain.object_id，最多 255 字。");
    require(typeof draft.enabled === "boolean", "啟用值無效。");
    require(["above", "below", "range"].includes(draft.operator), "比較方式無效。");
    if (draft.operator === "range") require(numeric(draft.minimum) && numeric(draft.maximum) && Number(draft.minimum) < Number(draft.maximum), "正常範圍須為有限數值且最小值 < 最大值；含端點為正常。");
    else require(numeric(draft.threshold), "門檻須為有限數值，不可空白。");
    require(seconds(draft.duration_seconds, 86400), "持續秒數須為 0–86400 的整數。");
    require(seconds(draft.cooldown_seconds, 604800), "冷卻秒數須為 0–604800 的整數。");
    require(["warning", "critical"].includes(draft.severity), "嚴重性無效。");
    require(typeof draft.action_opt_in === "boolean", "通知選項無效。");
    require(typeof draft.notify_on_recovery === "boolean", "恢復通知選項無效。");
    if (draft.action_opt_in) {
      require(draft.action_invalid !== true, "請修正原生服務編輯器的無效內容，避免送出舊值。");
      require(this._actionServices?.some(row => row.service === draft.service), "請選擇目前已註冊服務。");
      this._checkedAction({ service: draft.service, target: JSON.parse(draft.target_json), data: JSON.parse(draft.data_json) });
    }
  }

  _installNativeActionHandlers() {
    const picker = this.shadowRoot.querySelector('#rule-service-picker');
    const control = this.shadowRoot.querySelector('#rule-service-control');
    const draft = this._ruleDraft;
    if (!picker || !control || !draft || !this._canAlert()) return;
    picker.hass = this._hass; control.hass = this._hass;
    picker.disabled = this._alertWriting || Boolean(this._alertFlight || this._scopeFlight);
    control.disabled = picker.disabled; control.narrow = this._compact;
    if (picker._actionBound) return;
    picker._actionBound = true;
    const epoch = this._authorityEpoch;
    const owns = () => this._ownsAuthority(epoch) && this._canAlert() && this._ruleDraft === draft && !this._alertWriting
      && !this._alertFlight && !this._scopeFlight && this.shadowRoot.querySelector('#rule-service-picker') === picker
      && this.shadowRoot.querySelector('#rule-service-control') === control;
    const value = () => ({ action: draft.service, target: JSON.parse(draft.target_json), data: JSON.parse(draft.data_json) });
    picker.value = draft.service;
    try { control.value = value(); } catch (_error) { control.value = { action: draft.service, target: {}, data: {} }; }
    picker.addEventListener('value-changed', event => {
      if (!owns() || event.target !== picker || typeof event.detail?.value !== 'string') return;
      const service = event.detail.value;
      if (service === draft.service) return;
      draft.service = service;
      draft.target_json = '{}'; draft.data_json = '{}'; draft.action_invalid = false;
      control.value = value();
      const meta = this._actionServices?.find(row => row.service === service);
      const label = this.shadowRoot.querySelector('#action-metadata');
      if (label) label.textContent = `${meta?.name ?? service} · ${meta?.description ?? ''} · ${meta?.schema_checked ? '有原生結構驗證' : '結構未檢查'}；動態條件與實際執行結果不由預覽保證。儲存的是管理員授權委派。`;
    });
    control.addEventListener('value-changed', event => {
      if (!owns() || event.target !== control) return;
      if (event.detail?.isValid === false) { draft.action_invalid = true; return; }
      const updated = event.detail?.value;
      // Service identity belongs to the picker. Ignore initialization empties
      // and bubbled selector events; explicit target/data clears remain valid.
      if (!updated || updated.action !== draft.service) return;
      try {
        const action = this._checkedAction({ service: draft.service, target: updated.target ?? {}, data: updated.data ?? {} });
        draft.target_json = JSON.stringify(action.target, null, 2);
        draft.data_json = JSON.stringify(action.data, null, 2);
        draft.action_invalid = false;
      } catch (_error) {
        draft.action_invalid = true;
        // Retain the invalid submitted content for correction, never silently
        // substitute the previously valid action behind the visible control.
        try { draft.target_json = JSON.stringify(updated.target ?? {}, null, 2); draft.data_json = JSON.stringify(updated.data ?? {}, null, 2); } catch (_serializeError) { /* invalid flag still blocks Save */ }
        this._alertError = '服務內容不是有效靜態 JSON；未送出。';
      }
    });
  }

  _installAlertHandlers() {
    this._installNativeActionHandlers();
    this.shadowRoot.querySelector('#retry-action-services')?.addEventListener('click', () => this._loadActionServices());
    this.shadowRoot.querySelectorAll("button[data-ack-id]").forEach(button => button.addEventListener("click", () => this._acknowledgeAlert(button.dataset.ackId)));
    this.shadowRoot.querySelectorAll("button[data-close-id]").forEach(button => button.addEventListener("click", () => this._openCloseCandidate(button.dataset.closeId)));
    this.shadowRoot.querySelector("#confirm-close")?.addEventListener("click", () => this._confirmClose());
    this.shadowRoot.querySelector("#cancel-close")?.addEventListener("click", () => { if (this._operationsFlight) return; this._closeCandidate = null; this._render(true); });
    this.shadowRoot.querySelector("#close-reason")?.addEventListener("input", event => { if (this._closeCandidate) this._closeCandidate.draft = event.currentTarget.value; });
    this.shadowRoot.querySelector("#retry-operations")?.addEventListener("click", () => this._loadOperations());
    for (const rule of this._alertSnapshot?.rules ?? []) this.shadowRoot.querySelector(`#rule-notifications-${rule.id}`)?.addEventListener("click", () => this._changeRuleNotifications(rule.id));
    this.shadowRoot.querySelector("#retry-rule-notifications")?.addEventListener("click", () => this._loadRuleNotifications());
    this.shadowRoot.querySelector("#history-toggle")?.addEventListener("click", () => this._toggleHistory());
    this.shadowRoot.querySelector("#history-query")?.addEventListener("click", () => { this._readHistoryFilters(); this._loadHistory(true); });
    this.shadowRoot.querySelector("#history-next")?.addEventListener("click", () => this._loadHistory(false));
    this.shadowRoot.querySelector("#history-export")?.addEventListener("click", () => {
      this._readHistoryFilters();
      this._historyExportFormat = this.shadowRoot.querySelector("#history-format")?.value === "csv" ? "csv" : "json";
      this._historyExport = null;
      this._exportHistory();
    });
    this.shadowRoot.querySelector("#history-download")?.addEventListener("click", () => this._downloadHistory());
    this.shadowRoot.querySelectorAll("button[data-rule-edit]").forEach(button => button.addEventListener("click", () => this._editRule(Number(button.dataset.ruleEdit))));
    this.shadowRoot.querySelectorAll("button[data-rule-delete]").forEach(button => button.addEventListener("click", () => {
      if (!this._canAlert() || this._alertWriting || !this._alertSnapshot) return;
      const rule = this._alertSnapshot.rules[Number(button.dataset.ruleDelete)];
      if (!rule) return;
      this._deleteCandidate = { id: rule.id, revision: this._alertSnapshot.revision };
      this._render();
      this.shadowRoot.querySelector("#confirm-delete")?.focus();
    }));
    this.shadowRoot.querySelector("#confirm-delete")?.addEventListener("click", () => {
      if (this._deleteCandidate) this._mutateAlerting("delete_rule", { rule_id: this._deleteCandidate.id }, this._deleteCandidate.revision);
    });
    this.shadowRoot.querySelector("#cancel-delete")?.addEventListener("click", () => { if (this._alertWriting) return; this._deleteCandidate = null; this._render(); });
    this.shadowRoot.querySelector("#new-rule")?.addEventListener("click", () => this._newRule());
    const form = this.shadowRoot.querySelector("#rule-form");
    if (form?._alertHandlersInstalled) return;
    if (form) form._alertHandlersInstalled = true;
    this.shadowRoot.querySelector("#cancel-rule")?.addEventListener("click", () => { if (this._alertWriting) return; this._resetRuleEditor(); this._render(); });
    form?.addEventListener("submit", event => { event.preventDefault(); this._saveRule(); });
    this.shadowRoot.querySelectorAll("[data-rule-field]").forEach(control => {
      const update = event => {
        if (!this._ruleDraft || this._alertWriting) return;
        const field = event.currentTarget.dataset.ruleField;
        this._ruleDraft[field] = ["enabled", "action_opt_in", "notify_on_recovery"].includes(field) ? event.currentTarget.checked : event.currentTarget.value;
        // Keep the draft current without replacing the focused input on each keystroke.
        if (["operator", "action_opt_in"].includes(field)) this._render();
      };
      control.addEventListener("input", update);
      control.addEventListener("change", update);
    });
  }

  _saveView(view) {
    try { window.localStorage?.setItem(this._storageKey, view); } catch (_error) { /* storage is optional */ }
  }

  _exact(value, keys) {
    return value !== null && typeof value === "object" && !Array.isArray(value)
      && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key));
  }

  _validateMonitoringRows(rows) {
    const text = (value, max = 255) => typeof value === "string" && value.length > 0 && value.length <= max && !/[\u0000-\u001f]/.test(value);
    if (!Array.isArray(rows) || rows.length > 5000 || new Set(rows.map(row => row?.key)).size !== rows.length
      || !rows.every(row => this._exact(row, ["key", "registry_id", "entity_id", "name", "device_id", "source_domains", "missing", "disabled", "tombstoned"])
        && text(row.key, 512) && (row.registry_id === null || text(row.registry_id, 512))
        && text(row.entity_id) && /^[a-z_][a-z0-9_]*\.[a-z0-9_]+$/.test(row.entity_id) && text(row.name, 256)
        && (row.device_id === null || text(row.device_id, 512))
        && [row.missing, row.disabled, row.tombstoned].every(value => typeof value === "boolean")
        && Array.isArray(row.source_domains) && row.source_domains.length <= 100
        && row.source_domains.every(value => text(value, 128))
        && JSON.stringify([...new Set(row.source_domains)].sort()) === JSON.stringify(row.source_domains))) throw new Error("Invalid monitoring entities");
    return JSON.parse(JSON.stringify(rows));
  }

  _validateMonitoring(snapshot) {
    if (!this._exact(snapshot, ["schema_version", "revision", "available", "error", "confirmed", "entities"])
      || snapshot.schema_version !== 2 || !Number.isSafeInteger(snapshot.revision) || snapshot.revision < 0
      || typeof snapshot.available !== "boolean" || typeof snapshot.confirmed !== "boolean"
      || (snapshot.available ? snapshot.error !== null : typeof snapshot.error !== "string")) throw new Error("需要支援 monitoring v2 的新版後端；未載入全域設備。");
    const entities = this._validateMonitoringRows(snapshot.entities);
    if (!snapshot.available) throw new Error("監控設定無法使用；未載入全域設備。");
    return { ...snapshot, entities };
  }

  async _openMonitoring() {
    if (!this._canAlert() || !this._monitoring || this._scopeFlight || this._monitoringDraft) return;
    const draft = { revision: this._monitoring.revision, keys: new Set(this._monitoring.entities.map(row => row.key)),
      retained: this._monitoring.entities, rows: [], catalogId: null, complete: false, search: "", source: "mqtt", error: null };
    const epoch = this._authorityEpoch;
    this._monitoringDraft = draft;
    this._render();
    const cursors = new Set(), rows = [], keys = new Set();
    let cursor = null, total = null;
    try {
      do {
        const request = { type: "uninus_device_monitor/monitoring_catalog", ...(draft.catalogId ? { catalog_id: draft.catalogId, cursor } : {}) };
        const page = await this._hass.callWS(request);
        if (!this._ownsAuthority(epoch) || !this._canAlert() || this._monitoringDraft !== draft) return;
        if (!this._exact(page, ["catalog_id", "rows", "total", "next_cursor", "complete"])
          || typeof page.catalog_id !== "string" || !page.catalog_id || page.catalog_id.length > 512
          || !Number.isSafeInteger(page.total) || page.total < 0 || page.total > 5000
          || typeof page.complete !== "boolean" || !(page.next_cursor === null || typeof page.next_cursor === "string" && page.next_cursor.length > 0)
          || page.complete !== (page.next_cursor === null)
          || draft.catalogId !== null && draft.catalogId !== page.catalog_id
          || total !== null && total !== page.total) throw new Error("目錄不完整或身分已變更；請取消後重新開啟。");
        const checked = this._validateMonitoringRows(page.rows);
        if (checked.length > 200 || !page.complete && checked.length === 0) throw new Error("目錄頁面無效。");
        for (const row of checked) {
          if (keys.has(row.key)) throw new Error("目錄包含重複身分；請重新開啟。");
          keys.add(row.key); rows.push(row);
        }
        if (rows.length > page.total || rows.length > 5000 || page.next_cursor !== null && cursors.has(page.next_cursor)) throw new Error("目錄計數無效。");
        draft.catalogId = page.catalog_id; total = page.total; cursor = page.next_cursor;
        if (cursor !== null) cursors.add(cursor);
      } while (cursor !== null);
      if (rows.length !== total) throw new Error("目錄尚未完整載入；無法全選。");
      draft.rows = [...rows, ...draft.retained.filter(row => !keys.has(row.key))];
      draft.complete = true;
    } catch (error) {
      if (!this._ownsAuthority(epoch) || this._monitoringDraft !== draft) return;
      const mapped = this._operationError(error);
      if (mapped.kind === "denied") { this._denyOperations(mapped.message); return; }
      draft.error = "目錄無法完整載入；請取消後重新開啟。";
    }
    if (this._ownsAuthority(epoch) && this._monitoringDraft === draft) this._render(true);
  }

  _monitoringRows() {
    const draft = this._monitoringDraft;
    if (!draft) return [];
    return draft.rows.filter(row => (draft.source === "all" || draft.source === "unknown" ? draft.source === "all" || row.source_domains.length === 0 : row.source_domains.includes(draft.source))
      && `${row.name} ${row.entity_id}`.toLowerCase().includes(draft.search.toLowerCase()));
  }

  _toggleMonitoringKey(key, selected) {
    const draft = this._monitoringDraft;
    if (!this._canAlert() || !draft?.complete || this._scopeFlight || !draft.rows.some(row => row.key === key)) return;
    if (selected) draft.keys.add(key); else draft.keys.delete(key);
    this._render();
  }

  _monitoringEditor() {
    const draft = this._monitoringDraft;
    if (!draft || !this._canAlert()) return "";
    const rows = this._monitoringRows();
    const disabled = !draft.complete || this._scopeFlight ? "disabled" : "";
    const native = this._hasNativeEntityPicker();
    const sources = [...new Set(["mqtt", ...draft.rows.flatMap(row => row.source_domains)])].sort();
    return `<dialog id="monitoring-editor" aria-labelledby="monitoring-title"><div class="dialog-content alerting">
      <h3 id="monitoring-title">整合監控設定 · 選擇 Entity</h3><p>此 Save 會變更整合的監控清單，不是 Lovelace 顯示篩選。來源全選只加入這次目錄的 Entity；未來新增 MQTT 不會自動加入。${native ? '原生選單自帶搜尋與分組；已選項目以計數呈現。' : ''}</p>
      ${draft.error ? `<p role="alert">${this._escape(draft.error)}</p>` : ''}
      <p role="status">${draft.complete ? `已完整載入目錄；已選 ${draft.keys.size} 個` : '正在完整載入目錄；全選暫不可用。'}</p>
      <div class="rule-fields"><label>來源<select id="monitoring-source"><option value="all" ${draft.source === 'all' ? 'selected' : ''}>全部來源</option>${sources.map(source => `<option value="${this._escape(source)}" ${draft.source === source ? 'selected' : ''}>${this._escape(source)}</option>`).join('')}<option value="unknown" ${draft.source === 'unknown' ? 'selected' : ''}>來源未知（手動選擇）</option></select></label>
      ${native ? '' : `<label>搜尋 Entity<input id="monitoring-search" type="search" value="${this._escape(draft.search)}"></label>`}</div>
      <button id="select-source" type="button" ${disabled}>選擇全部 ${rows.length} 個（目前來源及搜尋）</button><button id="clear-source" type="button" ${disabled}>取消目前來源及搜尋的選擇</button>
      <p>來源未知／state-only Entity 可手動選擇；缺乏 Registry 穩定識別，重新建立或更名可能需要重新確認身分。缺失的既選 Entity 仍保留，可切換全部來源移除。</p>
      ${native ? '<div id="monitoring-native-picker" role="group" aria-label="原生 Entity 選單"></div>' : `<ul class="catalog-list">${rows.map(row => `<li><label><input type="checkbox" id="monitoring-row-${draft.rows.indexOf(row)}" ${draft.keys.has(row.key) ? 'checked' : ''} ${disabled}>${this._escape(row.name)} · <code>${this._escape(row.entity_id)}</code> · ${this._escape(row.source_domains.join(', ') || '來源未知')} ${row.missing || row.tombstoned ? '（缺失／已移除，保留身分）' : ''} ${row.disabled ? '（停用）' : ''}</label></li>`).join('')}</ul>`}
      <div><button id="save-monitoring" type="button" ${disabled}>儲存監控清單</button><button id="cancel-monitoring" type="button" ${this._scopeFlight ? 'disabled' : ''}>取消</button></div></div></dialog>`;
  }

  _installMonitoringHandlers() {
    this.shadowRoot.querySelector('#manage-monitoring')?.addEventListener('click', () => this._openMonitoring());
    this.shadowRoot.querySelector('#empty-manage-monitoring')?.addEventListener('click', () => this._openMonitoring());
    this.shadowRoot.querySelector('#empty-open-settings')?.addEventListener('click', () => { window.location.assign("/config/integrations"); });
    for (const btn of this.shadowRoot.querySelectorAll('[data-goto-view]')) {
      btn.addEventListener('click', () => this._selectView(btn.dataset.gotoView, true));
    }
    const dialog = this.shadowRoot.querySelector('#monitoring-editor');
    if (!dialog) return;
    if (!dialog.open) dialog.showModal?.();
    const draft = this._monitoringDraft;
    const owns = () => this._canAlert() && this._monitoringDraft === draft && this.shadowRoot.querySelector('#monitoring-editor') === dialog && !this._scopeFlight;
    for (const [index, row] of draft.rows.entries()) {
      const input = this.shadowRoot.querySelector(`#monitoring-row-${index}`);
      if (!input || input._monitoringBound) continue;
      input._monitoringBound = true;
      input.addEventListener('change', event => { if (owns()) this._toggleMonitoringKey(row.key, event.currentTarget.checked); });
    }
    const pickerHost = this.shadowRoot.querySelector('#monitoring-native-picker');
    if (pickerHost) {
      const nativeDefined = typeof globalThis.customElements?.get === "function" && !!globalThis.customElements.get("ha-selector");
      if (nativeDefined && !this._monitoringSelectorEl) {
        this._monitoringSelectorEl = globalThis.document.createElement("ha-selector");
      }
      const selector = this._monitoringSelectorEl;
      if (selector) {
        selector.hass = this._hass;
        selector.selector = this._entitySelectorSpec(draft);
        selector.value = this._selectorValue(draft);
        if (!selector._monitoringBound) {
          selector._monitoringBound = true;
          selector.addEventListener("value-changed", event => {
            // The selector element survives re-renders, so this listener must
            // not capture a per-render dialog node; draft identity plus an
            // open-editor check keep the same ownership semantics.
            if (!this._canAlert() || this._monitoringDraft !== draft || this._scopeFlight) return;
            if (!this.shadowRoot.querySelector("#monitoring-editor")) return;
            this._applySelectorValue(draft, event?.detail?.value);
          });
        }
        if (selector.parentNode !== pickerHost) pickerHost.appendChild?.(selector);
        // The HA frontend's internal picker → ha-selector-entity → ha-selector
        // value-changed propagation can stall inside embedded dialogs (verified
        // live on HA 2026.12: the nested entities picker updates its own value
        // without re-emitting). Bridge the picker directly so selections always
        // reach the draft; guarded optional chaining keeps older/newer frontends
        // and the fallback path working when the internal chain is absent.
        const entityEl = selector.shadowRoot?.querySelector?.("ha-selector-entity");
        const pickerEl = entityEl?.shadowRoot?.querySelector?.("ha-entities-picker");
        const attachBridge = picker => {
          if (picker._uninusBridgeBound) return;
          picker._uninusBridgeBound = true;
          picker.addEventListener("value-changed", event => {
            if (!this._canAlert() || this._monitoringDraft !== draft || this._scopeFlight) return;
            if (!this.shadowRoot.querySelector("#monitoring-editor")) return;
            // Ignore stale pickers replaced by a frontend re-render.
            const entityNow = selector.shadowRoot?.querySelector?.("ha-selector-entity");
            if (entityNow?.shadowRoot?.querySelector?.("ha-entities-picker") !== picker) return;
            const detail = event?.detail;
            const value = Array.isArray(detail) ? detail
              : Array.isArray(detail?.value) ? detail.value
                : Array.isArray(picker.value) ? picker.value : null;
            if (value) this._applySelectorValue(draft, value);
          });
        };
        if (pickerEl) attachBridge(pickerEl);
        else {
          // The frontend renders the picker chain asynchronously; retry until
          // it exists or the dialog closes.
          const tryAttach = attempt => {
            if (!this.shadowRoot.querySelector("#monitoring-editor") || attempt > 8) return;
            const entityNow = selector.shadowRoot?.querySelector?.("ha-selector-entity");
            const pickerNow = entityNow?.shadowRoot?.querySelector?.("ha-entities-picker");
            if (pickerNow) { attachBridge(pickerNow); return; }
            setTimeout(() => tryAttach(attempt + 1), 150 * (attempt + 1));
          };
          tryAttach(0);
        }
      }
    }
    if (dialog._monitoringBound) return;
    dialog._monitoringBound = true;
    dialog._catalogComplete = draft.complete;
    const cancel = () => { if (!owns()) return; this._monitoringDraft = null; this._render(); (this.shadowRoot.querySelector('#manage-monitoring') ?? this.shadowRoot.querySelector('#empty-manage-monitoring'))?.focus(); };
    dialog.addEventListener('cancel', event => { event.preventDefault(); cancel(); });
    this.shadowRoot.querySelector('#cancel-monitoring')?.addEventListener('click', cancel);
    this.shadowRoot.querySelector('#monitoring-source')?.addEventListener('change', event => { if (owns()) { draft.source = event.currentTarget.value; this._render(); } });
    this.shadowRoot.querySelector('#monitoring-search')?.addEventListener('input', event => { if (owns()) { draft.search = event.currentTarget.value; this._render(); } });
    this.shadowRoot.querySelector('#select-source')?.addEventListener('click', () => { if (!owns() || !draft.complete) return; for (const row of this._monitoringRows()) draft.keys.add(row.key); this._render(); });
    this.shadowRoot.querySelector('#clear-source')?.addEventListener('click', () => { if (!owns() || !draft.complete) return; for (const row of this._monitoringRows()) draft.keys.delete(row.key); this._render(); });
    this.shadowRoot.querySelector('#save-monitoring')?.addEventListener('click', () => this._saveMonitoring());
  }

  _hasNativeEntityPicker() {
    return typeof globalThis.customElements?.get === "function" && !!globalThis.customElements.get("ha-selector");
  }

  _entitySelectorSpec(draft) {
    const filter = draft.source !== "all" && draft.source !== "unknown" ? { filter: [{ integration: draft.source }] } : {};
    return { entity: { multiple: true, ...filter } };
  }

  _selectorValue(draft) {
    const out = [];
    for (const row of draft.rows) {
      if (row.entity_id && draft.keys.has(row.key) && !out.includes(row.entity_id)) out.push(row.entity_id);
    }
    return out;
  }

  _applySelectorValue(draft, ids) {
    const selected = new Set(Array.isArray(ids) ? ids : []);
    const scoped = new Set(this._monitoringRows().map(row => row.key));
    const next = new Set();
    for (const row of draft.rows) {
      if (row.entity_id && selected.has(row.entity_id)) { next.add(row.key); continue; }
      // Rows the native selector cannot represent (filtered out, missing,
      // tombstoned, disabled or state-only) keep their prior selection.
      if (draft.keys.has(row.key) && (!scoped.has(row.key) || row.missing || row.tombstoned || row.disabled || !row.entity_id)) next.add(row.key);
    }
    draft.keys = next;
    this._render();
  }

  async _saveMonitoring() {
    const draft = this._monitoringDraft;
    if (!this._canAlert() || !draft?.complete || this._scopeFlight || this._alertFlight || this._operationsFlight) return;
    const flight = { epoch: this._authorityEpoch, draft };
    const keys = [...draft.keys].sort();
    if (keys.length > 5000) { draft.error = "選擇數量過多；未送出。"; this._render(); return; }
    this._scopeFlight = flight;
    draft.error = null;
    this._render();
    try {
      const result = await this._hass.callWS({ type: "uninus_device_monitor/save_monitoring", expected_revision: draft.revision,
        entity_keys: keys, ...(draft.catalogId ? { catalog_id: draft.catalogId } : {}) });
      if (!this._ownsAuthority(flight.epoch) || !this._canAlert() || this._monitoringDraft !== draft) return;
      const snapshot = this._validateMonitoring(result);
      if (snapshot.revision !== draft.revision + 1 || !snapshot.confirmed
        || JSON.stringify(snapshot.entities.map(row => row.key).sort()) !== JSON.stringify(keys)) throw new Error("Unconfirmed monitoring save");
      this._monitoring = snapshot;
      this._monitoringDraft = null;
      this._snapshot = null;
      this._generation += 1;
      // Scope changes also change source revision; an existing rule/pause draft
      // deliberately retains its original CAS, never silently rebased here.
      this._queueRefresh(true);
      this._loadAlerting();
    } catch (error) {
      if (!this._ownsAuthority(flight.epoch) || this._monitoringDraft !== draft) return;
      const mapped = this._operationError(error);
      if (mapped.kind === "denied") { this._denyOperations(mapped.message); return; }
      const code = error?.error?.code ?? error?.code;
      draft.error = ["conflict", "revision_conflict"].includes(code) ? "版本衝突：草稿及原版本保留，請取消後重讀並重新確認。"
        : ["catalog_expired", "selection_changed"].includes(code) ? "目錄過期或 Entity 身分變更：草稿保留，請取消後重新開啟並人工確認；不會自動替換身分。"
          : "未確認持久儲存；草稿保留，請重讀設定後再試。";
    } finally {
      if (this._scopeFlight === flight) this._scopeFlight = null;
      if (this._ownsAuthority(flight.epoch)) this._render();
    }
  }

  _monitoringContent() {
    return `<section class="alerting" aria-label="整合監控設定"><h3>監控 Entity</h3>
      ${!this._monitoring?.confirmed || !this._monitoring.entities.length ? '<p>尚未選擇監控 Entity；請由管理員選擇監控清單。這不是全域健康狀態。</p>' : `<p>已選擇 ${this._monitoring.entities.length} 個 Entity；卡片篩選只會縮小此清單。</p>`}
      ${this._canAlert() ? '<button id="manage-monitoring" type="button">管理監控清單（整合設定）</button>' : ''}</section>`;
  }

  _inventoryReady() {
    return Boolean(this._config && this._hass) && !this._inventoryDenied
      && this._ownsAuthority(this._authorityEpoch);
  }

  _queueRefresh(immediate) {
    // Readiness is shared by public refresh intent and deferred/direct loads.
    // Keep one pending intent without timers until config/authority is usable.
    if (!this._inventoryReady()) {
      this._refreshNeeded = !this._inventoryDenied;
      return;
    }
    clearTimeout(this._refreshTimer);
    this._refreshTimer = null;
    this._refreshNeeded = false;
    const generation = ++this._generation;
    if (!this._snapshot) this._loading = true;
    this._render(true);
    if (immediate) {
      this._loadInventory(generation);
      return;
    }
    const epoch = this._authorityEpoch;
    this._refreshTimer = setTimeout(() => {
      if (!this._ownsAuthority(epoch) || generation !== this._generation) return;
      this._refreshTimer = null;
      this._loadInventory(generation);
    }, this._config.refresh_debounce);
  }

  async _loadInventory(generation) {
    if (generation !== this._generation) return;
    if (!this._inventoryReady()) {
      this._refreshNeeded = !this._inventoryDenied;
      return;
    }
    const epoch = this._authorityEpoch;
    this._activeGeneration = generation;
    let monitoringRead = true;
    this._loading = !this._snapshot;
    this._error = null;
    this._render(true);
    try {
      if (typeof this._hass?.callWS !== "function") throw new Error("hass.callWS is unavailable");
      const monitoring = this._validateMonitoring(await this._hass.callWS({ type: "uninus_device_monitor/monitoring" }));
      if (generation !== this._generation || !this._ownsAuthority(epoch)) return;
      this._monitoring = monitoring;
      monitoringRead = false;
      if (!monitoring.confirmed || monitoring.entities.length === 0) {
        this._snapshot = null;
        return;
      }
      const payload = { type: INVENTORY_COMMAND };
      for (const field of ["device_ids", "area_ids", "label_ids", "entity_ids"]) {
        if (this._config[field].length) payload[field] = [...this._config[field]];
      }
      const snapshot = await this._hass.callWS(payload);
      if (generation !== this._generation || !this._ownsAuthority(epoch)) return;
      this._validateSnapshot(snapshot);
      if (this._selectedDeviceId !== null && !snapshot.devices.some((device) => device.device_id === this._selectedDeviceId)) {
        this._dismissDeviceDetail("Selected device is no longer available.");
      } else {
        this._detailNotice = null;
      }
      this._snapshot = snapshot;
      this._source = "inventory";
    } catch (error) {
      if (generation !== this._generation || !this._ownsAuthority(epoch)) return;
      const mapped = this._operationError(error);
      if (mapped.kind === "denied") { this._denyOperations(mapped.message, true); return; }
      if (this._selectedDeviceId !== null) {
        this._dismissDeviceDetail("Selected device is no longer available.");
      }
      this._error = monitoringRead ? "監控設定無法讀取；需要支援 monitoring v2 的新版後端。未載入全域設備，請重讀或更新後端。" : "所選監控設備快照無法讀取，請重試。";
      // Never substitute cached states or a global inventory for selected-scope authority.
      this._snapshot = null;
      this._monitoring = null;
    } finally {
      if (this._activeGeneration === generation) this._activeGeneration = null;
      if (generation === this._generation && this._ownsAuthority(epoch)) {
        this._loading = false;
        this._render(true);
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

  _orphanLine(entity) {
    const meta = STATUS_META[entity.health?.level] || STATUS_META.unknown;
    const codes = (entity.health?.reasons ?? []).map((reason) => reason.code);
    const capped = codes.slice(0, 3).join("、") + (codes.length > 3 ? "…" : "");
    return `<li><code>${this._escape(entity.entity_id)}</code> — ${this._escape(meta.label)}${capped ? " · " + this._escape(capped) : ""}</li>`;
  }

  _command(devices) {
    const prioritized = [...devices].sort((left, right) => STATUS_ORDER[left._status] - STATUS_ORDER[right._status] || this._compareName(left, right));
    const orphans = this._snapshot?.orphan_entities ?? [];
    return `<section aria-labelledby="view-title"><h3 id="view-title">告警 · 即時設備健康</h3>
      <p class="scope-note">此處為即時設備健康狀態，不是持久告警紀錄。<span class="help" tabindex="0">?<span class="help-tip" role="tooltip">管理員持久告警列於下方；確認＝已知悉，不代表條件恢復；暫停＝僅影響此規則未來新告警的通知，已送出通知不會撤回；結案＝不再升級、保留稽核歷史，新觸發另開新事件，結案不會發送通知。</span></span></p>
      <div class="command-list">${prioritized.map((device) => this._deviceTile(device, true)).join("")}</div>
      ${orphans.length ? `<section class="orphans"><h4>未歸屬 Entity (${orphans.length})</h4><ul>${orphans.map((entity) => this._orphanLine(entity)).join("")}</ul></section>` : ""}
    </section>`;
  }

  _content(devices) {
    if (this._loading) return '<div class="state-message" role="status"><span class="spinner" aria-hidden="true"></span>Loading / 載入設備快照…</div>';
    if (this._view === "M") return this._monitoringPanel();
    if (this._view === "H") return this._historyContent();
    const unconfigured = this._monitoring && (!this._monitoring.confirmed || !this._monitoring.entities.length);
    if (unconfigured) return this._emptyState();
    if (!this._snapshot) return `<div class="state-message error" role="alert"><strong>WebSocket error</strong><span>${this._escape(this._error ?? "Inventory unavailable")}</span><button id="retry-inventory" type="button">重試</button></div>`;
    if (this._view === "L") return this._alertsPanel(devices);
    if (!devices.length && !(this._snapshot.orphan_entities.length)) return '<div class="state-message" role="status">沒有符合條件的設備 / No matching devices</div>';
    if (this._view === "B") return this._zones(devices);
    if (this._view === "O") return this._overview(devices);
    return this._matrix(devices);
  }

  _emptyState() {
    return `<div class="empty-state" role="status">
      <h3>尚未選擇監控 Entity</h3>
      <p>監控清單決定本卡片監看與告警的對象；尚未選取時不會呈現設備數據，這不是全域健康狀態。</p>
      <div class="empty-actions">
        ${this._canAlert() ? '<button id="empty-manage-monitoring" type="button" class="primary">＋ 選擇監控 Entity</button>' : ""}
        <button id="empty-open-settings" type="button">開啟整合設定</button>
      </div>
    </div>`;
  }

  _monitoringPanel() {
    const unconfigured = !this._monitoring?.confirmed || !this._monitoring.entities.length;
    if (unconfigured) return this._emptyState();
    return this._monitoringContent();
  }

  _overview(devices) {
    const counts = { healthy: 0, degraded: 0, unavailable: 0, unknown: 0, disabled: 0 };
    for (const device of devices) counts[device._status] = (counts[device._status] ?? 0) + 1;
    const active = this._persistentAlerts().filter((alert) => (alert.condition_status ?? alert.status) === "active");
    const tile = (value, label, tone) => `<div class="kpi ${tone}"><div class="kpi-n">${value}</div><div class="kpi-l">${label}</div></div>`;
    return `<section aria-labelledby="view-title" class="overview">
      <h3 id="view-title">總覽</h3>
      <div class="kpi-grid">
        ${tile(devices.length, "監控中 Entity", "")}
        ${tile(counts.healthy, "健康", "ok")}
        ${tile(counts.degraded, "警告", "warn")}
        ${tile(counts.unavailable, "無法使用", "crit")}
        ${tile(counts.unknown + counts.disabled, "未知／未監控", "off")}
      </div>
      <h4>作用中持久告警（前 3 筆）<span class="help" tabindex="0">?<span class="help-tip" role="tooltip">確認＝已知悉，不代表條件恢復；暫停＝僅影響此規則未來新告警的通知，已送出通知不會撤回；結案＝不再升級、保留稽核歷史，新觸發另開新事件，結案不會發送通知。</span></span></h4>
      ${active.length ? `<ul class="overview-alerts">${active.slice(0, 3).map((alert) => `<li><span class="sev sev-${this._escape(alert.severity ?? "unknown")}">${this._escape(alert.severity ?? "?")}</span> ${this._alertText(alert.name, 120)} · 值 ${this._alertText(alert.value)} · ${this._alertText(alert.entity_id)}<div class="row-actions"><button type="button" data-goto-view="L">至告警分頁處置</button></div></li>`).join("")}</ul>` : '<p class="muted">目前沒有作用中持久告警。</p>'}
      <p class="scope-note">設備明細見「色彩矩陣／區域泳道」分頁；清單管理見「監控清單」；事件處置與規則見「告警」。</p>
    </section>`;
  }

  _alertsPanel(devices) {
    return `${this._command(devices)}${this._alertingContent()}`;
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
    if (event.key === "Home") target = "O";
    if (event.key === "End") target = "H";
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
    const scroll = [], seen = new Set();
    for (let node = this; node && !seen.has(node); node = node.assignedSlot ?? node.parentNode ?? node.host) {
      seen.add(node);
      if (typeof node.scrollTop === "number") scroll.push([node, node.scrollTop, node.scrollLeft]);
    }
    const page = document.scrollingElement;
    if (page && !seen.has(page)) scroll.push([page, page.scrollTop, page.scrollLeft]);
    return { focus, dialogScrollTop: dialog?.open ? dialog.scrollTop : null, scroll };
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

  _render(background = false) {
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
        header.appbar { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:8px; padding:12px 16px; color:var(--primary-text-color); background:var(--card-background-color); border-bottom:1px solid var(--divider-color); }
        header.appbar .brand { display:flex; align-items:center; gap:10px; min-width:0; }
        header.appbar h2 { font-size:1.05rem; }
        header.appbar p { margin:0; font-size:.78rem; color:var(--secondary-text-color); }
        .ver-chip { flex:none; padding:2px 8px; border-radius:999px; font-size:.72rem; color:var(--secondary-text-color); background:var(--secondary-background-color); }
        h2,h3,h4,p { margin:0; }
        nav { display:flex; flex-wrap:wrap; gap:2px; padding:0 10px; border-bottom:1px solid var(--divider-color); }
        button,select,input { font:inherit; }
        nav button { display:flex; align-items:center; gap:6px; min-height:44px; padding:0 14px; border:0; border-bottom:2px solid transparent; margin-bottom:-1px; border-radius:0; cursor:pointer; color:var(--secondary-text-color); background:transparent; }
        nav button small { color:var(--secondary-text-color); font-size:.72rem; }
        nav button:hover { color:var(--primary-text-color); }
        nav button[aria-selected="true"] { color:var(--primary-color); border-bottom-color:var(--primary-color); font-weight:700; }
        .kpi-grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(120px,1fr)); gap:10px; margin:12px 0; }
        .kpi { padding:10px 12px; border:1px solid var(--divider-color); border-radius:10px; }
        .kpi-n { font-size:1.5rem; font-weight:800; font-variant-numeric:tabular-nums; }
        .kpi-l { font-size:.78rem; color:var(--secondary-text-color); }
        .kpi.ok .kpi-n { color:var(--success-color,#2e7d32); } .kpi.warn .kpi-n { color:var(--warning-color,#ed6c02); } .kpi.crit .kpi-n { color:var(--error-color,#c62828); }
        .kpi.off .kpi-n { color:var(--disabled-text-color,#757575); }
        .overview-alerts { list-style:none; padding:0; margin:10px 0; display:grid; gap:8px; }
        .overview-alerts li { padding:10px 12px; border:1px solid var(--divider-color); border-left:4px solid var(--warning-color,#ed6c02); border-radius:8px; }
        .sev { display:inline-block; padding:1px 8px; border-radius:999px; font-size:.72rem; font-weight:700; background:var(--secondary-background-color); }
        .sev-critical, .sev-crit { color:var(--error-color,#c62828); } .sev-warning, .sev-warn { color:var(--warning-color,#ed6c02); }
        .help { position:relative; display:inline-grid; place-items:center; width:16px; height:16px; margin-left:6px; border:1px solid var(--divider-color); border-radius:50%; font-size:.68rem; color:var(--secondary-text-color); cursor:help; vertical-align:middle; }
        .help .help-tip { display:none; position:absolute; z-index:9; top:20px; right:-8px; width:min(340px,70vw); padding:10px 12px; border-radius:8px; background:#22303c; color:#e8eef2; font-size:.78rem; line-height:1.7; text-align:start; box-shadow:0 2px 8px rgb(0 0 0 / .25); }
        .help:hover .help-tip, .help:focus .help-tip, .help:focus-within .help-tip { display:block; }
        .empty-state { display:grid; place-items:center; gap:10px; min-height:220px; padding:32px 20px; text-align:center; color:var(--secondary-text-color); }
        .empty-state h3 { color:var(--primary-text-color); }
        .empty-state p { max-width:520px; line-height:1.7; }
        .empty-actions { display:flex; gap:10px; flex-wrap:wrap; justify-content:center; }
        .empty-actions button { min-height:42px; padding:0 16px; border:1px solid var(--divider-color); border-radius:8px; cursor:pointer; color:var(--primary-text-color); background:var(--card-background-color); }
        .empty-actions button.primary { color:#fff; background:var(--primary-color); border-color:var(--primary-color); }
        .detail-notice { margin:12px 16px 0; padding:10px 12px; border:1px solid color-mix(in srgb,var(--warning-color,#ed6c02) 45%,transparent); border-left:4px solid var(--warning-color,#ed6c02); border-radius:8px; background:color-mix(in srgb,var(--warning-color,#ed6c02) 10%,transparent); overflow-wrap:anywhere; }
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
        .alerting { padding:16px; border-top:2px solid var(--divider-color,#ccc); min-width:0; overflow-wrap:anywhere; }
        .alerting h4,.alerting p { margin:10px 0; }
        .alerting ul { padding-left:22px; margin:10px 0; }
        .alerting li { min-width:0; margin-bottom:12px; }
        .alerting button { min-height:44px; min-width:44px; max-width:100%; padding:7px 12px; margin:4px 6px 4px 0; white-space:normal; overflow-wrap:anywhere; cursor:pointer; }
        .alerting button:disabled { cursor:wait; }
        .alerting [role="alert"] { color:var(--error-color,#c62828); }
        #rule-form { margin:14px 0; min-width:0; max-width:100%; }
        #rule-form fieldset { min-inline-size:0; width:100%; margin:0; padding:12px; border:1px solid var(--divider-color,#ccc); border-radius:10px; }
        #rule-form legend { max-width:100%; overflow-wrap:anywhere; }
        .rule-fields { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(260px,100%),1fr)); gap:12px; min-width:0; }
        .rule-fields label { display:grid; align-content:start; gap:6px; min-width:0; font-size:.9rem; }
        .rule-fields input,.rule-fields select { width:100%; min-width:0; min-height:40px; padding:7px 9px; color:var(--primary-text-color); background:var(--card-background-color,#fff); border:1px solid var(--divider-color,#aaa); border-radius:6px; }
        .rule-fields .rule-check { display:flex; align-items:center; grid-column:1 / -1; min-height:44px; }
        .rule-check input { flex:none; width:20px; min-height:20px; height:20px; margin:0 5px 0 0; }
        .rule-actions { display:flex; flex-wrap:wrap; }
        .compact .toolbar { grid-template-columns:1fr; } .compact nav button { flex:1 1 90px; padding-inline:8px; }
        @media (max-width:560px) { .toolbar { grid-template-columns:1fr; } nav button { flex:1 1 90px; padding-inline:8px; } header,main { padding:14px; } }
      </style>
      <ha-card class="shell ${this._compact ? "compact" : ""}">
        <header class="appbar"><div class="brand"><h2>UNiNUS Device Monitoring Center</h2><span class="ver-chip">v${CARD_VERSION}</span></div><p>M5 開發中 · 設備監看與持久數值告警</p></header>
        ${this._config.allow_view_switch ? `<nav role="tablist" aria-label="監控檢視">${VIEWS.map((view) => `<button type="button" role="tab" id="monitor-tab-${view.id}" data-view="${view.id}" aria-selected="${this._view === view.id}" tabindex="${this._view === view.id ? 0 : -1}" aria-controls="monitor-view">${view.label}<small>${view.hint}</small></button>`).join("")}</nav>` : ""}
        ${["A", "B"].includes(this._view) ? `<section class="toolbar" aria-label="篩選與排序">
          <label>搜尋設備<input id="device-filter" type="search" value="${this._escape(this._search)}" placeholder="名稱、ID、區域"></label>
          <label>健康狀態<select id="status-filter"><option value="all"${this._statusFilter === "all" ? " selected" : ""}>全部</option><option value="healthy"${this._statusFilter === "healthy" ? " selected" : ""}>健康</option><option value="degraded"${this._statusFilter === "degraded" ? " selected" : ""}>降級</option><option value="unavailable"${this._statusFilter === "unavailable" ? " selected" : ""}>無法使用</option><option value="unknown"${this._statusFilter === "unknown" ? " selected" : ""}>未知</option><option value="disabled"${this._statusFilter === "disabled" ? " selected" : ""}>已停用</option></select></label>
          <label>排序<select id="sort-order"><option value="name"${this._sortOrder === "name" ? " selected" : ""}>名稱</option><option value="status"${this._sortOrder === "status" ? " selected" : ""}>異常優先</option><option value="area"${this._sortOrder === "area" ? " selected" : ""}>區域</option></select></label>
        </section>` : ""}
        ${this._source === "legacy" ? `<p class="source-warning" role="alert">WebSocket inventory 無法使用；目前為 entity_ids 相容模式 / legacy fallback，並非完整 Registry 設備資料。${this._error ? ` ${this._escape(this._error)}` : ""}</p>` : this._error ? `<p class="source-warning" role="alert">WebSocket: ${this._escape(this._error)}</p>` : ""}
        ${this._detailNotice ? `<p class="detail-notice" role="status">${this._escape(this._detailNotice)}</p>` : ""}
        ${showSummary ? this._summary(devices) : ""}
        <main id="monitor-view"${this._config.allow_view_switch ? ` role="tabpanel" aria-labelledby="monitor-tab-${this._view}"` : ""} aria-live="polite">${this._content(devices)}</main>
        <dialog id="device-detail" aria-labelledby="device-detail-title"></dialog>
        ${this._permissionNotice ? `<p class="source-warning" role="alert">${this._escape(this._permissionNotice)}</p>` : ""}
        ${this._monitoringEditor()}
      </ha-card>`;
    const selectedDevice = this._selectedDeviceId === null ? null : this._findDevice(this._selectedDeviceId);
    const dialogContent = selectedDevice && this._snapshot?.schema_version === 2 ? this._dialogContent(selectedDevice) : null;
    if (markup === this._renderedMarkup && dialogContent === this._renderedDialogContent) return;
    const renderState = this._captureRenderState();
    const monitoringDialog = this._canAlert() && this._monitoringDraft?.complete && !this._scopeFlight
      && this.shadowRoot.querySelector('#monitoring-editor');
    const form = monitoringDialog?._catalogComplete ? monitoringDialog : background && this._canAlert() && this._alertSnapshot && this._ruleDraft
      && !this._alertWriting && this.shadowRoot.querySelector("#rule-form");
    const activeInForm = form?.contains?.(this.shadowRoot.activeElement);
    const template = form && typeof document.createElement === "function" ? document.createElement("template") : null;
    if (template && typeof template.content?.querySelector === "function") {
      // Never detach the editor or its ancestors: native number inputs retain
      // an internal edit buffer/caret that cannot be reconstructed from value.
      // markup is card-generated; every dynamic value passes _escape().
      template.innerHTML = markup;
      if (form === monitoringDialog) {
        // Keep the open modal and its native controls connected while typing.
        // Reconcile dependent rows/counts too, not just a stale editor shell.
        const next = template.content.querySelector('#monitoring-editor');
        for (const selector of ['[role="status"]', '#select-source', '#clear-source', '#save-monitoring', '#cancel-monitoring']) {
          const current = form.querySelector(selector), replacement = next.querySelector(selector);
          current.textContent = replacement.textContent;
          if ('disabled' in current) current.disabled = replacement.disabled;
        }
        const error = form.querySelector('[role="alert"]'), nextError = next.querySelector('[role="alert"]');
        if (nextError) {
          if (error) error.textContent = nextError.textContent;
          else form.querySelector('[role="status"]').before(nextError);
        } else error?.remove();
        const list = form.querySelector('.catalog-list');
        // Native picker mode renders no catalog list; skip row reconciliation.
        if (list) {
        const existing = new Map([...list.children].map(item => [item.querySelector('input').id, item]));
        const wanted = [...next.querySelector('.catalog-list').children];
        const ids = new Set(wanted.map(item => item.querySelector('input').id));
        for (const [id, item] of existing) if (!ids.has(id)) item.remove();
        for (const [index, item] of wanted.entries()) {
          const input = item.querySelector('input'), current = existing.get(input.id) ?? item;
          const checkbox = current.querySelector('input');
          checkbox.checked = input.checked; checkbox.disabled = input.disabled;
          if (list.children[index] !== current) list.insertBefore(current, list.children[index] ?? null);
        }
        }
      }
      const patchAroundForm = (target, source) => {
        const keep = [...target.children].find(child => child === form || child.contains(form));
        const replacement = [...source.children].find(child => keep.id ? child.id === keep.id : child.tagName === keep.tagName);
        if (keep !== form) {
          keep.className = replacement.className;
          patchAroundForm(keep, replacement);
        }
        for (const child of [...target.childNodes]) if (child !== keep) child.remove();
        let after = false;
        for (const child of [...source.childNodes]) {
          if (child === replacement) { after = true; continue; }
          target.insertBefore(child, after ? null : keep);
        }
      };
      patchAroundForm(this.shadowRoot, template.content);
    } else this.shadowRoot.innerHTML = markup;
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
    this.shadowRoot.querySelector("#retry-alerting")?.addEventListener("click", () => this._loadAlerting());
    this._installAlertHandlers();
    this._installMonitoringHandlers();
    if (!activeInForm) this._restoreRenderState(renderState);
    // Restore synchronously after focus, including slotted/shadow ancestors.
    // Never schedule a later restoration that can override new user scrolling.
    for (const [node, top, left] of renderState.scroll) {
      node.scrollTop = top;
      if (typeof left === "number") node.scrollLeft = left;
    }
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
