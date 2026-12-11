-- Indizes für den AGE-Graphen wipro_knowledge (bisher nur auf dem Server unter
-- runs/full-e24-v2b/import-logs/graph-indexes.sql, siehe docs/extraktion-zusammenfuehrung.md).
-- Legt alle Labels aus relation_schema vorab an und pro Label einen GIN-Index auf properties
-- (MATCH/MERGE mit Eigenschafts-Map), pro Kantenlabel zusätzlich einen Ausdrucksindex auf owner_doc_id.
-- B-Bäume auf start_id/end_id legt AGE beim Anlegen eines Kantenlabels selbst an (<Label>_start_id_idx);
-- die früher zusätzlich angelegten <Label>_start_id/_end_id waren doppelt und werden entfernt.
-- Wiederholbar; vor `wipro sync-graph` bzw. einmalig auf bestehenden Graphen ausführen:
--   docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/graph-indexes.sql

\set ON_ERROR_STOP on
BEGIN;
LOAD 'age';
SET LOCAL search_path = ag_catalog, public;
SET LOCAL client_min_messages = warning;

DO $$
DECLARE
    graph_name constant text := 'wipro_knowledge';
    vertex_labels constant text[] := ARRAY['Document', 'Contract', 'Organization', 'Person', 'Product',
                                           'Pool', 'Location', 'Service', 'Project'];
    edge_labels constant text[] := ARRAY['DESCRIBES', 'HAS_PARTY', 'REFERENCES', 'AMENDS', 'SUPERSEDES',
                                         'MENTIONS', 'HAS_PRODUCT', 'APPLIES_TO'];
    label text;
    is_edge boolean;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM ag_graph WHERE name = graph_name) THEN
        RAISE EXCEPTION 'Graph % fehlt (wipro init-graph)', graph_name;
    END IF;
    FOREACH label IN ARRAY vertex_labels || edge_labels LOOP
        is_edge := label = ANY(edge_labels);
        IF NOT EXISTS (SELECT 1 FROM ag_label l JOIN ag_graph g ON g.graphid = l.graph
                       WHERE g.name = graph_name AND l.name = label) THEN
            IF is_edge THEN
                PERFORM create_elabel(graph_name::cstring, label::cstring);
            ELSE
                PERFORM create_vlabel(graph_name::cstring, label::cstring);
            END IF;
        END IF;
        EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I.%I USING gin (properties)',
                       label || '_properties_gin', graph_name, label);
        IF is_edge THEN
            EXECUTE format('CREATE INDEX IF NOT EXISTS %I ON %I.%I '
                           '(ag_catalog.agtype_access_operator(VARIADIC ARRAY[properties, %L::ag_catalog.agtype]))',
                           label || '_owner_doc_id', graph_name, label, '"owner_doc_id"');
            -- Duplikate der AGE-eigenen <Label>_start_id_idx / <Label>_end_id_idx
            EXECUTE format('DROP INDEX IF EXISTS %I.%I', graph_name, label || '_start_id');
            EXECUTE format('DROP INDEX IF EXISTS %I.%I', graph_name, label || '_end_id');
        END IF;
    END LOOP;
END;
$$;

COMMIT;
