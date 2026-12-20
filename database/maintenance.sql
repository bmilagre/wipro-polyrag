-- Laufende Pflege der Datenbank im Betrieb (docs/pflege.md). Additiv, wiederholbar.
-- Einmal pro Datenbank nach database/performance.sql ausführen; die Zeitsteuerung folgt danach
-- mit database/maintenance-jobs.sql (pg_cron). Ohne pg_cron läuft die Prozedur auch manuell
-- (CALL wipro_maintain('manual')) und meldet fällige Neubauten nur im Protokoll.
--   docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/maintenance.sql
--
-- Aufgabenteilung im Betrieb:
--   Autovacuum (PostgreSQL)  VACUUM/ANALYZE laufend, hier pro Tabelle enger eingestellt
--   pg_cron                  ruft die Prozedur zeitgesteuert auf und führt alles aus, was nicht in
--                            einer Prozedur laufen darf (VACUUM, REINDEX/CREATE INDEX CONCURRENTLY)
--   wipro_maintain()         prüft, entscheidet, plant Neubauten ein und protokolliert Kennzahlen
--   Importbefehle der CLI    rufen wipro_maintain('import') nach ingest, import-extractions, sync-graph

\set ON_ERROR_STOP on

-- Protokoll: eine Zeile pro Aktion; 'metrics' enthält den Zustand jeder Tabelle als Zeitreihe.
CREATE TABLE IF NOT EXISTS wipro_maintenance_log (
    id          bigserial PRIMARY KEY,
    run_id      uuid NOT NULL,
    logged_at   timestamptz NOT NULL DEFAULT clock_timestamp(),
    trigger     text NOT NULL CHECK (trigger IN ('schedule', 'import', 'manual')),
    action      text NOT NULL,
    target      text,
    duration_ms numeric,
    details     jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS wipro_maintenance_log_logged_at_idx ON wipro_maintenance_log (logged_at);
COMMENT ON TABLE wipro_maintenance_log IS
    'Pflegeprotokoll (docs/pflege.md): Aktionen von wipro_maintain(), Dauer und Tabellenkennzahlen.';

-- Zustand der ANN-Indizes: Chunks beim letzten Aufbau, geplanter Neubau.
CREATE TABLE IF NOT EXISTS wipro_index_state (
    index_name    text PRIMARY KEY,
    rows_at_build bigint NOT NULL CHECK (rows_at_build >= 0),
    built_at      timestamptz NOT NULL,
    pending_job   text
);

-- Autovacuum enger als der Default (20 % / 10 % geänderte Zeilen), damit Statistiken und
-- Sichtbarkeitskarte nach Importen schneller nachgeführt werden.
ALTER TABLE documents SET (autovacuum_vacuum_scale_factor = 0.05, autovacuum_analyze_scale_factor = 0.02);
ALTER TABLE chunks SET (autovacuum_vacuum_scale_factor = 0.05, autovacuum_analyze_scale_factor = 0.02);


-- Schemas der AGE-Graphen (leer ohne AGE, z. B. in wipro oder Testschemas).
CREATE OR REPLACE FUNCTION wipro_graph_namespaces() RETURNS SETOF oid
LANGUAGE plpgsql STABLE AS $$
BEGIN
    IF to_regclass('ag_catalog.ag_graph') IS NOT NULL THEN
        RETURN QUERY EXECUTE 'SELECT namespace::oid FROM ag_catalog.ag_graph';
    END IF;
END;
$$;


-- Plant einen einzelnen Befehl als einmaligen pg_cron-Job ein (in ca. 2 Minuten). pg_cron führt ihn
-- als eigene Anweisung ausserhalb jeder Transaktion aus; dort sind REINDEX/CREATE INDEX CONCURRENTLY
-- erlaubt, in einer Prozedur nicht. Ohne pg_cron: NULL (der Aufrufer protokolliert den Befehl).
CREATE OR REPLACE FUNCTION wipro_schedule_once(job_name text, command text) RETURNS text
LANGUAGE plpgsql AS $$
DECLARE
    at timestamp;
BEGIN
    IF to_regnamespace('cron') IS NULL THEN
        RETURN NULL;
    END IF;
    -- clock_timestamp(), nicht now(): now() ist der Start der Pflege-Transaktion. Sichtbar wird der Job
    -- für pg_cron erst mit deren Commit; ein verpasster Zeitpunkt wird von wipro_schedule_expired erkannt.
    at := date_trunc('minute', clock_timestamp() AT TIME ZONE coalesce(current_setting('cron.timezone', true), 'GMT'))
          + interval '2 minutes';
    -- Fester Zeitpunkt (Minute Stunde Tag Monat): läuft einmal; die nächste Pflege räumt den Job ab.
    PERFORM cron.schedule(job_name,
                          format('%s %s %s %s *', extract(minute FROM at)::int, extract(hour FROM at)::int,
                                 extract(day FROM at)::int, extract(month FROM at)::int),
                          command);
    RETURN job_name;
END;
$$;


-- Ist der feste Zeitpunkt eines Einmal-Jobs ("Minute Stunde Tag Monat *", wipro_schedule_once) seit mehr
-- als p_grace verstrichen? Dann hat pg_cron ihn verpasst (z. B. Commit der Pflege erst danach) und er
-- liefe erst in einem Jahr. Andere Zeitpläne: false.
CREATE OR REPLACE FUNCTION wipro_schedule_expired(schedule text, p_grace interval DEFAULT '10 minutes')
RETURNS boolean
LANGUAGE plpgsql STABLE AS $$
DECLARE
    part text[] := regexp_split_to_array(trim(schedule), '\s+');
    local_now timestamp := clock_timestamp() AT TIME ZONE coalesce(current_setting('cron.timezone', true), 'GMT');
    at timestamp;
BEGIN
    IF array_length(part, 1) <> 5 OR part[5] <> '*' OR NOT (part[1] ~ '^\d+$' AND part[2] ~ '^\d+$'
                                                             AND part[3] ~ '^\d+$' AND part[4] ~ '^\d+$') THEN
        RETURN false;
    END IF;
    BEGIN
        at := make_timestamp(extract(year FROM local_now)::int, part[4]::int, part[3]::int,
                             part[2]::int, part[1]::int, 0);
    EXCEPTION WHEN datetime_field_overflow OR invalid_datetime_format THEN
        RETURN false;
    END;
    IF at > local_now + interval '1 day' THEN      -- Jahreswechsel: eingeplant im Vorjahr
        at := at - interval '1 year';
    END IF;
    RETURN at < local_now - p_grace;
END;
$$;


CREATE OR REPLACE PROCEDURE wipro_maintain(p_trigger text DEFAULT 'schedule',
                                           p_ann_growth numeric DEFAULT 0.10,
                                           p_analyze_share numeric DEFAULT 0.05)
LANGUAGE plpgsql AS $$
DECLARE
    run uuid := gen_random_uuid();
    has_cron boolean := to_regnamespace('cron') IS NOT NULL;
    started timestamptz;
    r record;
    job record;
    n bigint;
    growth numeric;
    command text;
    scheduled text;
    found_job boolean;
BEGIN
    -- Nie zwei Läufe gleichzeitig (Zeitplan und Import können zusammenfallen).
    IF NOT pg_try_advisory_xact_lock(hashtext('wipro_maintain')) THEN
        INSERT INTO wipro_maintenance_log (run_id, trigger, action, details)
        VALUES (run, p_trigger, 'skipped', '{"reason": "anderer Pflegelauf aktiv"}');
        RETURN;
    END IF;

    -- 0) Verpasste Einmal-Jobs (nie gelaufen, Zeitpunkt vorbei) entfernen; die Schritte 4-6 planen sie neu ein.
    IF has_cron THEN
        FOR job IN EXECUTE $q$
            SELECT j.jobname, j.schedule FROM cron.job j
            WHERE (j.jobname LIKE 'wipro-reindex-%' OR j.jobname LIKE 'wipro-index-%')
              AND NOT EXISTS (SELECT 1 FROM cron.job_run_details d WHERE d.jobid = j.jobid)$q$ LOOP
            CONTINUE WHEN NOT wipro_schedule_expired(job.schedule);
            EXECUTE 'SELECT cron.unschedule($1)' USING job.jobname;
            UPDATE wipro_index_state SET pending_job = NULL WHERE pending_job = job.jobname;
            INSERT INTO wipro_maintenance_log (run_id, trigger, action, target, details)
            VALUES (run, p_trigger, 'job_expired', job.jobname, jsonb_build_object('schedule', job.schedule));
        END LOOP;
    END IF;

    -- 1) Eingeplante Neubauten abschliessen: Ergebnis aus pg_cron übernehmen, Job entfernen.
    FOR r IN SELECT * FROM wipro_index_state WHERE pending_job IS NOT NULL LOOP
        CONTINUE WHEN NOT has_cron;
        EXECUTE $q$
            SELECT d.status, d.return_message, d.start_time, d.end_time
            FROM cron.job j JOIN cron.job_run_details d ON d.jobid = j.jobid
            WHERE j.jobname = $1 ORDER BY d.runid DESC LIMIT 1$q$ INTO job USING r.pending_job;
        IF NOT EXISTS (SELECT 1 FROM cron.job WHERE jobname = r.pending_job) THEN
            UPDATE wipro_index_state SET pending_job = NULL WHERE index_name = r.index_name;
            CONTINUE;                       -- Job von Hand entfernt: beim nächsten Lauf neu prüfen
        END IF;
        CONTINUE WHEN job.status IS NULL OR job.status NOT IN ('succeeded', 'failed');
        IF job.status = 'succeeded' THEN
            SELECT count(*) INTO n FROM chunks;
            UPDATE wipro_index_state SET rows_at_build = n, built_at = job.end_time, pending_job = NULL
            WHERE index_name = r.index_name;
        ELSE
            UPDATE wipro_index_state SET pending_job = NULL WHERE index_name = r.index_name;
        END IF;
        EXECUTE 'SELECT cron.unschedule($1)' USING r.pending_job;
        INSERT INTO wipro_maintenance_log (run_id, trigger, action, target, duration_ms, details)
        VALUES (run, p_trigger, CASE job.status WHEN 'succeeded' THEN 'rebuild_done' ELSE 'rebuild_failed' END,
                r.index_name, extract(epoch FROM job.end_time - job.start_time) * 1000,
                jsonb_build_object('job', r.pending_job, 'message', job.return_message));
    END LOOP;
    -- Einmalige Index-Anlagen (Graph-Labels) nach der Ausführung ebenfalls abräumen.
    IF has_cron THEN
        FOR job IN EXECUTE $q$
            SELECT j.jobname, d.status, d.return_message, d.start_time, d.end_time
            FROM cron.job j JOIN LATERAL (SELECT * FROM cron.job_run_details x WHERE x.jobid = j.jobid
                                          ORDER BY x.runid DESC LIMIT 1) d ON true
            WHERE j.jobname LIKE 'wipro-index-%' AND d.status IN ('succeeded', 'failed')$q$ LOOP
            EXECUTE 'SELECT cron.unschedule($1)' USING job.jobname;
            INSERT INTO wipro_maintenance_log (run_id, trigger, action, target, duration_ms, details)
            VALUES (run, p_trigger, CASE job.status WHEN 'succeeded' THEN 'index_created' ELSE 'index_failed' END,
                    job.jobname, extract(epoch FROM job.end_time - job.start_time) * 1000,
                    jsonb_build_object('message', job.return_message));
        END LOOP;
    END IF;

    -- 2) Statistiken: ANALYZE, wo seit der letzten Analyse viele Zeilen geändert wurden oder noch
    --    nie analysiert wurde (Autovacuum wartet je nach Last länger; nach Importen sofort nötig).
    FOR r IN
        SELECT s.relid::regclass AS rel, s.n_mod_since_analyze AS changed, s.n_live_tup AS live
        FROM pg_stat_user_tables s JOIN pg_class c ON c.oid = s.relid
        WHERE c.relnamespace = current_schema()::regnamespace OR c.relnamespace IN (SELECT wipro_graph_namespaces())
    LOOP
        CONTINUE WHEN NOT (r.changed > greatest(50, p_analyze_share * r.live)
                           OR (SELECT reltuples < 0 FROM pg_class WHERE oid = r.rel));
        started := clock_timestamp();
        EXECUTE format('ANALYZE %s', r.rel);
        INSERT INTO wipro_maintenance_log (run_id, trigger, action, target, duration_ms, details)
        VALUES (run, p_trigger, 'analyze', r.rel::text, extract(epoch FROM clock_timestamp() - started) * 1000,
                jsonb_build_object('changed_rows', r.changed, 'live_rows', r.live));
    END LOOP;

    -- 3) GIN-Zwischenlisten (fastupdate) einarbeiten, damit Abfragen sie nicht linear lesen.
    FOR r IN
        SELECT c.oid::regclass AS idx
        FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid JOIN pg_am am ON am.oid = c.relam
        WHERE am.amname = 'gin' AND i.indisvalid
          AND (c.relnamespace = current_schema()::regnamespace
               OR c.relnamespace IN (SELECT wipro_graph_namespaces()))
    LOOP
        started := clock_timestamp();
        n := gin_clean_pending_list(r.idx);
        CONTINUE WHEN n = 0;
        INSERT INTO wipro_maintenance_log (run_id, trigger, action, target, duration_ms, details)
        VALUES (run, p_trigger, 'gin_pending_list', r.idx::text,
                extract(epoch FROM clock_timestamp() - started) * 1000, jsonb_build_object('pages', n));
    END LOOP;

    -- 4) ANN-Indizes: IVFFlat lernt seine Listen nur beim Aufbau; wächst oder schrumpft der Bestand
    --    um mehr als p_ann_growth, sinkt der Recall -> Neubau. HNSW wird inkrementell gepflegt und nur
    --    neu gebaut, wenn er ungültig ist (z. B. abgebrochener Aufbau).
    SELECT count(*) INTO n FROM chunks;
    FOR r IN
        SELECT c.oid::regclass AS idx, am.amname AS method, i.indisvalid AS valid, s.*
        FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid JOIN pg_am am ON am.oid = c.relam
        LEFT JOIN wipro_index_state s ON s.index_name = c.oid::regclass::text
        WHERE i.indrelid = 'chunks'::regclass AND am.amname IN ('hnsw', 'ivfflat')
    LOOP
        IF r.index_name IS NULL THEN       -- erstmals gesehen: aktueller Bestand gilt als Aufbaustand
            INSERT INTO wipro_index_state (index_name, rows_at_build, built_at)
            VALUES (r.idx::text, n, now());
            INSERT INTO wipro_maintenance_log (run_id, trigger, action, target, details)
            VALUES (run, p_trigger, 'ann_registered', r.idx::text, jsonb_build_object('rows', n, 'method', r.method));
            CONTINUE;
        END IF;
        CONTINUE WHEN r.pending_job IS NOT NULL;
        growth := abs(n - r.rows_at_build)::numeric / greatest(r.rows_at_build, 1);
        CONTINUE WHEN r.valid AND NOT (r.method = 'ivfflat' AND growth > p_ann_growth);
        command := format('REINDEX INDEX CONCURRENTLY %s', r.idx);
        scheduled := wipro_schedule_once('wipro-reindex-' || r.idx::text, command);
        UPDATE wipro_index_state SET pending_job = scheduled WHERE index_name = r.idx::text;
        INSERT INTO wipro_maintenance_log (run_id, trigger, action, target, details)
        VALUES (run, p_trigger, CASE WHEN scheduled IS NULL THEN 'rebuild_due' ELSE 'rebuild_scheduled' END,
                r.idx::text,
                jsonb_build_object('method', r.method, 'valid', r.valid, 'rows_at_build', r.rows_at_build,
                                   'rows', n, 'growth', round(growth, 4), 'command', command));
    END LOOP;
    -- Verwaiste Zustände (Index gelöscht) entfernen.
    DELETE FROM wipro_index_state WHERE to_regclass(index_name) IS NULL;

    -- 5) Übrige ungültige Indizes (abgebrochenes CREATE/REINDEX CONCURRENTLY) neu bauen.
    FOR r IN
        SELECT c.oid::regclass AS idx
        FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid JOIN pg_am am ON am.oid = c.relam
        WHERE NOT i.indisvalid AND am.amname NOT IN ('hnsw', 'ivfflat')
          AND (c.relnamespace = current_schema()::regnamespace
               OR c.relnamespace IN (SELECT wipro_graph_namespaces()))
    LOOP
        command := format('REINDEX INDEX CONCURRENTLY %s', r.idx);
        scheduled := wipro_schedule_once('wipro-index-reindex-' || r.idx::text, command);
        INSERT INTO wipro_maintenance_log (run_id, trigger, action, target, details)
        VALUES (run, p_trigger, CASE WHEN scheduled IS NULL THEN 'rebuild_due' ELSE 'rebuild_scheduled' END,
                r.idx::text, jsonb_build_object('valid', false, 'command', command));
    END LOOP;

    -- 6) Graph (nur mit AGE): jedes Label braucht seinen GIN-Index auf properties (sonst liest jedes MATCH/MERGE die
    --    ganze Tabelle, docs/extraktion-zusammenfuehrung.md). Neue Labels entstehen beim Import.
    FOR r IN EXECUTE CASE WHEN to_regclass('ag_catalog.ag_label') IS NULL THEN 'SELECT NULL::regclass AS rel, NULL::text AS label, NULL::"char" AS kind WHERE false' ELSE $q$
        SELECT l.relation::regclass AS rel, l.name::text AS label, l.kind
        FROM ag_catalog.ag_label l JOIN ag_catalog.ag_graph g ON g.graphid = l.graph
        WHERE l.name NOT LIKE '\_ag\_label\_%'
          AND NOT EXISTS (SELECT 1 FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid
                          JOIN pg_am am ON am.oid = c.relam
                          WHERE i.indrelid = l.relation AND am.amname = 'gin')$q$ END
    LOOP
        command := format('CREATE INDEX CONCURRENTLY IF NOT EXISTS %I ON %s USING gin (properties)',
                          r.label || '_properties_gin', r.rel);
        IF has_cron THEN
            EXECUTE 'SELECT EXISTS (SELECT 1 FROM cron.job WHERE jobname = $1)' INTO found_job
            USING 'wipro-index-' || r.label;
            CONTINUE WHEN found_job;        -- Anlage bereits eingeplant
        END IF;
        scheduled := wipro_schedule_once('wipro-index-' || r.label, command);
        INSERT INTO wipro_maintenance_log (run_id, trigger, action, target, details)
        VALUES (run, p_trigger, CASE WHEN scheduled IS NULL THEN 'index_due' ELSE 'index_scheduled' END,
                r.rel::text, jsonb_build_object('label', r.label, 'command', command));
    END LOOP;

    -- 7) Speicherung von chunks: ausser chunk_text alles inline (performance.sql). Eine neue Spalte
    --    landete sonst in TOAST und jeder doc_id-Filter läse pro Zeile TOAST. Nur melden: die
    --    Korrektur braucht VACUUM FULL (exklusive Sperre) und gehört in ein Wartungsfenster.
    FOR r IN
        SELECT attname FROM pg_attribute
        WHERE attrelid = 'chunks'::regclass AND attnum > 0 AND NOT attisdropped AND attlen = -1
          AND attname <> 'chunk_text' AND attstorage <> 'p'
    LOOP
        INSERT INTO wipro_maintenance_log (run_id, trigger, action, target, details)
        VALUES (run, p_trigger, 'warning', 'chunks.' || r.attname,
                jsonb_build_object('reason', 'Spalte nicht inline (STORAGE PLAIN), siehe performance.sql'));
    END LOOP;

    -- 8) Kennzahlen als Zeitreihe: Grösse, tote Zeilen, letzte (Auto-)Vacuum/Analyze je Tabelle.
    INSERT INTO wipro_maintenance_log (run_id, trigger, action, details)
    SELECT run, p_trigger, 'metrics', jsonb_build_object(
        'database_bytes', pg_database_size(current_database()),
        'tables', jsonb_object_agg(s.relid::regclass::text, jsonb_build_object(
            'live_rows', s.n_live_tup, 'dead_rows', s.n_dead_tup,
            'changed_since_analyze', s.n_mod_since_analyze,
            'heap_bytes', pg_relation_size(s.relid),
            'toast_bytes', coalesce(pg_relation_size(c.reltoastrelid), 0),
            'index_bytes', pg_indexes_size(s.relid),
            'last_vacuum', greatest(s.last_vacuum, s.last_autovacuum),
            'last_analyze', greatest(s.last_analyze, s.last_autoanalyze),
            'autovacuum_count', s.autovacuum_count)))
    FROM pg_stat_user_tables s JOIN pg_class c ON c.oid = s.relid
    WHERE c.relnamespace = current_schema()::regnamespace OR c.relnamespace IN (SELECT wipro_graph_namespaces());

    -- 9) Aufbewahrung: Protokoll 180 Tage, pg_cron-Laufdetails 30 Tage (wächst sonst unbegrenzt).
    DELETE FROM wipro_maintenance_log WHERE logged_at < now() - interval '180 days';
    IF has_cron THEN
        EXECUTE $q$DELETE FROM cron.job_run_details WHERE end_time < now() - interval '30 days'$q$;
    END IF;
END;
$$;

COMMENT ON PROCEDURE wipro_maintain(text, numeric, numeric) IS
    'Laufende Pflege (docs/pflege.md): Statistiken, GIN-Zwischenlisten, ANN-Neubau, ungültige Indizes, '
    'Graph-Label-Indizes, Speicherprüfung von chunks, Kennzahlen. Aufruf durch pg_cron und die Importbefehle.';
