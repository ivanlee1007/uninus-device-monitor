// Temporary live acceptance helper. No passwords or token access.
export async function auditPermissions(hass, expectedUserId) {
  const user = await hass.callWS({ type: 'auth/current_user' });
  const identity = {
    id: user.id,
    name: user.name,
    is_admin: user.is_admin,
    is_owner: user.is_owner,
  };
  if (!expectedUserId || user.id !== expectedUserId || user.is_admin !== false || user.is_owner !== false) {
    return { passed: false, reason: 'wrong_user_or_privileged_session', user: identity, checks: [] };
  }
  const rule = {
    id: 'm4-permission-denied-fixture', name: 'M4 denied fixture',
    entity_id: 'sensor.udm_m4_permission_fixture', enabled: false,
    operator: 'above', threshold: 30, minimum: null, maximum: null,
    duration_seconds: 60, cooldown_seconds: 300, severity: 'warning', action: null,
  };
  const commands = [
    { type: 'uninus_device_monitor/alerting' },
    { type: 'uninus_device_monitor/save_rule', expected_revision: 0, rule },
    { type: 'uninus_device_monitor/delete_rule', expected_revision: 0, rule_id: rule.id },
  ];
  const checks = [];
  for (const command of commands) {
    try {
      await hass.callWS(command);
      checks.push({ command: command.type, denied: false, code: 'unexpected_success', dataPrinted: false });
    } catch (error) {
      const code = typeof error?.code === 'string' ? error.code : 'unexpected_failure';
      checks.push({ command: command.type, denied: code === 'unauthorized', code, dataPrinted: false });
    }
  }
  let inventory;
  try {
    const snapshot = await hass.callWS({ type: 'uninus_device_monitor/inventory' });
    inventory = {
      passed: snapshot?.schema_version === 2 && Array.isArray(snapshot?.devices),
      schemaVersion: snapshot?.schema_version,
      deviceCount: Array.isArray(snapshot?.devices) ? snapshot.devices.length : null,
    };
  } catch {
    inventory = { passed: false, reason: 'inventory_request_failed' };
  }
  return { passed: checks.every(c => c.denied) && inventory.passed, user: identity, checks, inventory };
}
