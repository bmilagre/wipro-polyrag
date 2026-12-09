-- Zeitsteuerung der Pflege mit pg_cron (docs/pflege.md). Wiederholbar: cron.schedule ersetzt
-- gleichnamige Jobs. Voraussetzungen: database/maintenance.sql, pg_cron in shared_preload_libraries
-- und cron.database_name = diese Datenbank (compose.yaml: wipro_v3).
--   docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/maintenance-jobs.sql
--
-- pg_cron sendet jeden Befehl als eigene Anweisung über eine eigene Verbindung (Autocommit). Deshalb
-- laufen hier VACUUM und (über wipro_schedule_once) REINDEX/CREATE INDEX CONCURRENTLY, die innerhalb
-- einer Prozedur verboten sind. Zeiten in cron.timezone (compose.yaml: Europe/Zurich).

\set ON_ERROR_STOP on
CREATE EXTENSION IF NOT EXISTS pg_cron;

-- Stündlich: Statistiken, GIN-Zwischenlisten, ANN-Neubau planen, Prüfungen, Kennzahlen.
SELECT cron.schedule('wipro-maintain', '7 * * * *', $$CALL public.wipro_maintain('schedule')$$);

-- Nächtlich: VACUUM mit ANALYZE der Haupttabellen (Autovacuum läuft zusätzlich laufend);
-- SKIP_LOCKED überspringt gesperrte Tabellen statt zu warten, z. B. während eines Imports.
SELECT cron.schedule('wipro-vacuum-nightly', '30 2 * * *',
                     $$VACUUM (ANALYZE, SKIP_LOCKED) public.documents, public.chunks$$);

SELECT jobname, schedule, command FROM cron.job WHERE jobname LIKE 'wipro-%' ORDER BY jobname;
