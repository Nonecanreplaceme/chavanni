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
