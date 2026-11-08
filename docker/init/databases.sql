-- Bei leerem Volume automatisch, bei vorhandenem Volume einmal manuell ausführen.
-- Wiederholbar; der bisherige Bestand in wipro wird nicht verändert.
\set ON_ERROR_STOP on
SELECT 'CREATE DATABASE wipro_v3'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'wipro_v3')
\gexec

\connect wipro_v3
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_search;
CREATE EXTENSION IF NOT EXISTS age;
