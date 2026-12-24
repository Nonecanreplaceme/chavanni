-- Chavanni schema v9: refresh plugin results when the ledger changes, and plugin alerts that outlive
-- an update of their plugin (issue #272).

-- The ledger version that a plugin's cards and alerts were made from. NULL: run it again.
ALTER TABLE plugin_state ADD COLUMN input_version TEXT;

-- The source of a plugin alert was `plugin:<id>@<version>`, so an update started its alerts afresh.
-- Keep the newest alert of each key, then drop the version.
DELETE FROM alert_deliveries WHERE alert_id IN (
    SELECT a.id FROM alerts a WHERE a.source LIKE 'plugin:%@%' AND EXISTS (
        SELECT 1 FROM alerts b
        WHERE b.source LIKE 'plugin:%@%' AND b.dedup_key = a.dedup_key AND b.id > a.id
          AND substr(b.source, 1, instr(b.source, '@')) = substr(a.source, 1, instr(a.source, '@'))
    )
);
DELETE FROM alerts WHERE id IN (
    SELECT a.id FROM alerts a WHERE a.source LIKE 'plugin:%@%' AND EXISTS (
        SELECT 1 FROM alerts b
        WHERE b.source LIKE 'plugin:%@%' AND b.dedup_key = a.dedup_key AND b.id > a.id
          AND substr(b.source, 1, instr(b.source, '@')) = substr(a.source, 1, instr(a.source, '@'))
    )
);
UPDATE alerts SET source = substr(source, 1, instr(source, '@') - 1) WHERE source LIKE 'plugin:%@%';

-- Alerts of plugins that are off or removed never closed. Those of plugins that are on close when
-- the plugin next runs.
UPDATE alerts
SET state = 'resolved', snoozed_until = NULL,
    resolved_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'),
    updated_at = strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')
WHERE source LIKE 'plugin:%' AND state IN ('active', 'snoozed') AND (
    substr(source, 8) NOT IN (SELECT plugin_id FROM plugin_state WHERE enabled = 1)
    OR EXISTS (SELECT 1 FROM app_settings WHERE key = 'plugins_enabled' AND value = 'false')
);
UPDATE alert_deliveries
SET status = 'cancelled', next_attempt_at = NULL
WHERE status = 'pending'
  AND alert_id IN (SELECT id FROM alerts WHERE source LIKE 'plugin:%' AND state = 'resolved');
