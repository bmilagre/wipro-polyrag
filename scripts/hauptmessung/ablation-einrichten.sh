#!/usr/bin/env bash
# Ablation V3-T (E52) bzw. V3-G (E53, drittes Argument `v3g`) einrichten: eigener Ordner neben der Hauptmessung, gleiche Fragedateien,
# Datensatz und Datenbank; nur der Quellcode kommt vom Ablations-Commit. Schreibt nur unter ~/wipro-runs.
#   ablation-einrichten.sh <commit12> <src.tar.gz aus git archive> [v3t|v3g]
# Danach (V3-T; bei V3-G Ordner ablation-v3g und Phasen v3g-entwicklung v3g-test v3g-erag):  WIPRO_RUN=~/wipro-runs/ablation-v3t setsid nohup bash ~/wipro-runs/ablation-v3t/kette.sh \
#            v3t-entwicklung v3t-test v3t-erag > /dev/null 2>&1 &
#          WIPRO_RUN=~/wipro-runs/ablation-v3t setsid nohup bash ~/wipro-runs/ablation-v3t/ram-waechter.sh > /dev/null 2>&1 &
set -euo pipefail
SHA=${1:?Commit (12 Zeichen) fehlt}; TAR=${2:?Quellarchiv (git archive HEAD) fehlt}
ABL=${3:-v3t}; [ "$ABL" = v3t ] || [ "$ABL" = v3g ] || { echo "FEHLER: Ablation v3t oder v3g"; exit 1; }
SRC=~/wipro-runs/src/wipro-polyrag-$SHA; HAUPT=~/wipro-runs/haupt; H=~/wipro-runs/ablation-$ABL
[ -f $HAUPT/erag/PHASE_DONE ] || { echo "FEHLER: Hauptmessung (erag) nicht abgeschlossen"; exit 1; }
[ "$SHA" != "$(cat $HAUPT/COMMIT)" ] || { echo "FEHLER: Commit der Hauptmessung, nicht der Ablation"; exit 1; }
if [ ! -d $SRC ]; then mkdir -p $SRC; tar -xzf $TAR -C $SRC; fi
grep -q -- '--type-family' $SRC/src/wipro/cli.py || { echo "FEHLER: $SRC kennt --type-family nicht"; exit 1; }
[ "$ABL" = v3t ] || grep -q -- '--fill-graph-only' $SRC/src/wipro/cli.py || { echo "FEHLER: $SRC kennt --fill-graph-only nicht"; exit 1; }
mkdir -p $H
cp "$(dirname "$0")"/{haupt,kette,zusammenfassen,ram-waechter}.sh $H/ && chmod +x $H/*.sh
echo $SHA > $H/COMMIT
cp $HAUPT/DATASET_DIR $HAUPT/ERAG_QUESTIONS $H/
ln -sfn $HAUPT/fragen $H/fragen
(cd $H/fragen && sha256sum -c --quiet SHA256SUMS) || { echo "FEHLER: Fragedateien verändert"; exit 1; }
echo "eingerichtet: $H, Quelle $SRC, Fragen aus $HAUPT/fragen"
