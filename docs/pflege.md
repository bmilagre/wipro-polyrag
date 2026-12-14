# Pflege der Datenbank im Betrieb

Stand 2026-12-07. Ergänzt [performance.md](performance.md): dort die Indizes und Speicherung, hier
wie sie im Betrieb gepflegt werden, wenn neue Dokumente, Extraktionen und Graphkanten hinzukommen.

## Ziel und Begründung

Pflegbarkeit (Wartbarkeit im Sinne von ISO/IEC 25010) zeigt sich nicht beim einmaligen Aufbau,
sondern im Betrieb: Der Bestand wächst über die vorhandenen Importbefehle (`ingest --extend`,
`import-extractions`, `project-attributes`, `sync-graph`), Statistiken veralten, Tabellen und
Indizes blähen sich auf, und approximative Indizes verlieren Qualität (IVFFlat lernt seine Listen
nur beim Aufbau). Ein einmal von Hand ausgeführter Befehl bildet nur den Zustand direkt nach dem
Aufbau ab. Die Pflege ist deshalb so eingerichtet, wie sie im Betrieb liefe: automatisch und
zeitgesteuert im DBMS, mit Protokoll, aus dem sich Aufwand und Zustand über die Zeit ablesen lassen.
Für den Evaluationsdatensatz kommen keine Dokumente hinzu; die Pflege ist trotzdem eingerichtet und
geprüft, damit ihr Aufwand belegt und nicht nur geschätzt ist.

## Aufbau

| Baustein | Aufgabe | Datei |
|---|---|---|
| Autovacuum (PostgreSQL) | `VACUUM`/`ANALYZE` laufend; für `documents` und `chunks` enger eingestellt (5 % statt 20 % geänderte Zeilen für VACUUM, 2 % statt 10 % für ANALYZE) | `database/maintenance.sql` |
| pg_cron 1.6.7 (Erweiterung, im Image) | Zeitplaner im DBMS: ruft die Prozedur stündlich auf, nächtliches `VACUUM (ANALYZE)`, führt eingeplante Neubauten aus | `database/maintenance-jobs.sql`, `docker/Dockerfile`, `compose.yaml` |
| `wipro_maintain()` (Stored Procedure) | prüft, entscheidet, plant ein, protokolliert | `database/maintenance.sql` |
| `wipro_maintenance_log` | eine Zeile pro Aktion mit Dauer; pro Lauf eine Zeile `metrics` mit Grösse, toten Zeilen, letztem (Auto-)Vacuum/Analyze je Tabelle | `database/maintenance.sql` |
| `wipro_index_state` | Chunks beim letzten Aufbau eines ANN-Index, eingeplanter Neubau | `database/maintenance.sql` |

Jobs (Zeiten in `cron.timezone` = Europe/Zurich):

| Job | Zeitplan | Befehl |
|---|---|---|
| `wipro-maintain` | stündlich, Minute 7 | `CALL public.wipro_maintain('schedule')` |
| `wipro-vacuum-nightly` | täglich 02:30 | `VACUUM (ANALYZE, SKIP_LOCKED) public.documents, public.chunks` |
| `wipro-reindex-<index>`, `wipro-index-<label>` | einmalig, von der Prozedur eingeplant | `REINDEX INDEX CONCURRENTLY …` bzw. `CREATE INDEX CONCURRENTLY …` |

Schritte von `wipro_maintain(trigger, ann_growth = 0.10, analyze_share = 0.05)`:

0. Verpasste Einmal-Jobs entfernen (Aktion `job_expired`): ein `wipro-reindex-*`/`wipro-index-*`-Job
   ohne Lauf, dessen fester Zeitpunkt seit mehr als 10 Minuten vorbei ist (`wipro_schedule_expired`).
   Die Schritte 4–6 planen ihn im selben Lauf neu ein. Ohne diesen Schritt liefe ein Job, dessen
   Zeitpunkt beim Commit der Pflege schon vorbei war, erst ein Jahr später, und bis dahin blockierte
   er den Neubau des Index.
1. Eingeplante Neubauten abschliessen: Ergebnis aus `cron.job_run_details` übernehmen, Aufbaustand
   aktualisieren, einmaligen Job entfernen.
2. `ANALYZE` für Tabellen mit mehr als 5 % geänderten Zeilen seit der letzten Analyse oder ohne
   Statistik (wichtig direkt nach Importen, bevor Autovacuum dran ist).
3. GIN-Zwischenlisten (`fastupdate`) mit `gin_clean_pending_list` einarbeiten (JSONB-Index und
   Graph-Labels).
4. ANN-Indizes: IVFFlat bei mehr als 10 % Wachstum oder Schwund seit dem Aufbau neu bauen; HNSW
   nur, wenn ungültig (er wird inkrementell gepflegt).
5. Übrige ungültige Indizes (abgebrochenes `CONCURRENTLY`) neu bauen.
6. Graph: Labels ohne GIN-Index auf `properties` erhalten einen (neue Labels entstehen beim Import).
7. Prüfen, ob alle Spalten von `chunks` ausser `chunk_text` inline bleiben; sonst Warnung (die
   Korrektur braucht `VACUUM FULL` mit exklusiver Sperre und gehört in ein Wartungsfenster).
8. Kennzahlen protokollieren; 9. Protokoll nach 180 Tagen, pg_cron-Laufdetails nach 30 Tagen löschen.

Zwei Läufe gleichzeitig (Zeitplan und Import) verhindert eine Advisory-Sperre; der zweite wird als
`skipped` protokolliert. Ohne pg_cron (z. B. in der Datenbank `wipro` oder in Tests) protokolliert
die Prozedur fällige Neubauten als `rebuild_due`/`index_due` mit dem auszuführenden Befehl.

## Warum ein Teil der Pflege nicht in der Prozedur laufen darf

Funktionen und Prozeduren laufen in PostgreSQL immer innerhalb einer Transaktion: eine Funktion
als Teil der aufrufenden Anweisung, eine Prozedur mit `CALL`, die zwar `COMMIT` ausführen darf,
aber ihre Anweisungen intern über die Server-Programmierschnittstelle (SPI) absetzt. Für den Server
ist keine dieser Anweisungen eine eigenständige Anweisung auf oberster Ebene. Befehle, die
`PreventInTransactionBlock()` aufrufen, brechen dort ab („cannot be executed from a function“ bzw.
„… inside a transaction block“):

- **`VACUUM`** verwaltet seine Transaktionen selbst: pro Tabelle (und deren TOAST-Tabelle) eine
  eigene, die es zwischendurch committet, damit Sperren kurz bleiben. Vor allem bestimmt VACUUM,
  welche alten Zeilenversionen keine laufende Transaktion mehr sehen kann (xmin-Horizont). Liefe es
  in einer umgebenden Transaktion, hielte deren eigener Snapshot den Horizont fest; Zeilen, die erst
  danach ungültig wurden, könnten nie entfernt werden.
- **`REINDEX`/`CREATE INDEX CONCURRENTLY`** bauen ohne Schreibsperre in mehreren Phasen, jede in
  einer eigenen Transaktion: (1) neuen, noch ungültigen Index im Katalog anlegen, committen;
  (2) warten, bis alle Transaktionen beendet sind, die den neuen Index noch nicht kennen, dann aus
  einem Snapshot aufbauen, committen; (3) erneut warten und die in der Zwischenzeit geschriebenen
  Zeilen nachtragen (Validierung), committen; (4) neuen und alten Index tauschen, warten, alten
  löschen. Innerhalb einer umgebenden Transaktion könnte zwischen den Phasen nicht committet werden,
  und das Warten auf „alle älteren Transaktionen“ würde auf die eigene warten.
- **Erlaubt** sind dagegen `ANALYZE` (aktualisiert nur `pg_statistic`, in der laufenden Transaktion),
  `gin_clean_pending_list` (eine Funktion) und ein normales `REINDEX` (eine Transaktion, aber mit
  Sperre: Schreiben auf die Tabelle und Abfragen über den Index warten bis zum Ende).

**pg_cron** ist ein Hintergrundprozess des Servers. Zur geplanten Zeit öffnet er eine eigene
Verbindung und sendet den Befehl als einfache Anweisung im Autocommit, also auf oberster Ebene.
Deshalb plant `wipro_maintain()` Neubauten nur ein (`wipro_schedule_once`: einmaliger Job in ca.
2 Minuten, gerechnet ab `clock_timestamp()`, nicht ab dem Start der Pflege-Transaktion) und pg_cron
führt sie aus. Sichtbar wird der Job erst mit dem Commit der Prozedur; dauert sie länger, greift
Schritt 0 beim nächsten Lauf. Die Alternative `dblink` (Prozedur öffnet eine zweite
Verbindung zu sich selbst) wurde verworfen: Die zweite Sitzung wartet in Phase 2 auf die Transaktion
der aufrufenden Prozedur, während diese auf das Ergebnis der zweiten Sitzung wartet. Diese
gegenseitige Wartesituation erkennt der Deadlock-Detektor nicht, weil eine Seite auf eine
Netzwerkantwort statt auf eine Sperre wartet.

## Was ein Import auslöst

Die Importbefehle rufen nach erfolgreichem Lauf (nicht bei `--dry-run`) `wipro_maintain('import')`
auf, sofern die Prozedur in der Datenbank existiert; das Ergebnis steht im Ausgabe-JSON unter
`maintenance`. Ein Fehler der Pflege bricht den Import nicht ab.

| Import | betroffene Strukturen | Pflege |
|---|---|---|
| `ingest --extend` (neue Dokumente, Chunks, Embeddings) | B-Bäume, BM25, HNSW/IVFFlat, TOAST von `chunk_text` | sofort `ANALYZE`; IVFFlat ab 10 % Wachstum neu; BM25 und HNSW pflegen sich selbst |
| `import-extractions`, `project-attributes` (JSONB, typisierte Spalten) | GIN auf `extraction_candidates`, Teilindizes | `ANALYZE`, GIN-Zwischenliste einarbeiten; tote Zeilen durch Autovacuum/nachts |
| `sync-graph` (AGE-Knoten und -Kanten) | Label-Tabellen, GIN je Label, `owner_doc_id` | `ANALYZE` der Label-Tabellen, GIN-Zwischenlisten; neue Labels erhalten ihren GIN-Index |
| Schemaänderung an `chunks` (neue Textspalte) | TOAST-Verhalten | Warnung im Protokoll, Korrektur im Wartungsfenster |

## Lokal geprüft

An der lokalen Kopie des Server-Clusters (162'910 Chunks, Image mit pg_cron 1.6.7):

| Prüfung | Ergebnis |
|---|---|
| erster Lauf `wipro_maintain` | 0.9 s; fand nicht eingearbeitete GIN-Zwischenlisten auf sechs Graph-Indizes (bis 18 Seiten) und arbeitete sie ein |
| IVFFlat, simuliertes Wachstum 12 % (Aufbaustand von Hand auf 145'000 gesetzt) | Neubau eingeplant, pg_cron führte `REINDEX INDEX CONCURRENTLY` aus: 17.5 s, keine Abfrage blockiert oder fehlgeschlagen (261 Suchen); Median während des Neubaus IVFFlat 43 → 63 ms, exakt 87 → 128 ms; nächster Lauf übernahm das Ergebnis und entfernte den Job |
| Graph-Label ohne GIN-Index (`Pool_properties_gin` gelöscht) | Anlage eingeplant, `CREATE INDEX CONCURRENTLY` in 0.15 s, Job entfernt |
| nächtliches `VACUUM (ANALYZE)` von `documents` und `chunks` | 8.8 s |
| stündlicher Job `wipro-maintain` ohne Eingriff (16:07) | von pg_cron selbständig ausgeführt, 0.25 s, Kennzahlen protokolliert |
| `tests/test_maintenance.py` (ohne pg_cron) | Wiederholbarkeit, IVFFlat fällig nach Wachstum, HNSW nicht, Speicherprüfung, ANALYZE nach Import, Sperre gegen gleichzeitige Läufe |

HNSW-Neubau zum Vergleich (performance.md): 2 min 10 s, ebenfalls ohne Sperre mit `CONCURRENTLY`.

## Grenzen

- Die 10-%-Schwelle für IVFFlat ist eine Vorgabe, nicht gemessen; belegen liesse sie sich nur mit
  echtem Wachstum (Recall vor und nach Importwellen ohne Neubau).
- pg_cron läuft in einer Datenbank (`cron.database_name` = `wipro_v3`). Die Datenbank `wipro`
  wird nur von Autovacuum gepflegt; Jobs dafür wären mit `cron.schedule_in_database` möglich.
- Nach einem unsauberen Stopp des Servers (z. B. `docker rm -f`) setzt PostgreSQL die
  Aktivitätszähler zurück; Schritt 2 sieht dann keine Änderungen, bis das nächtliche
  `VACUUM (ANALYZE)` die Statistiken erneuert.
- Neubauten laufen sofort (ca. 2 Minuten nach der Entscheidung), nicht in einem Wartungsfenster;
  mit `CONCURRENTLY` blockiert das nicht, kostet während des Aufbaus aber Antwortzeit.

## Anwenden

```
docker compose build db && docker compose up -d db      # Image mit pg_cron, compose.yaml lädt es
docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/maintenance.sql
docker compose exec -T db psql -U wipro -d wipro_v3 -v ON_ERROR_STOP=1 < database/maintenance-jobs.sql
```

Protokoll lesen:

```sql
SELECT logged_at, trigger, action, target, round(duration_ms) AS ms
FROM wipro_maintenance_log WHERE action <> 'metrics' ORDER BY id DESC LIMIT 20;
SELECT jobname, status, start_time, end_time - start_time AS dauer
FROM cron.job_run_details JOIN cron.job USING (jobid) ORDER BY runid DESC LIMIT 20;
```
