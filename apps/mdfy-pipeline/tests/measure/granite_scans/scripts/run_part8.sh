#!/bin/zsh
# SPEC-115 part 8 runs. Environment (all absolute paths, none written into the tree):
#   PY_GRANITE  measurement interpreter       PY_DOCLING  pinned Docling runtime interpreter
#   WEIGHTS     Granite 500M weights folder    WORKER      docling_structured_child.py
#   RUNS        output folder for the runs     LOGS        folder for the /usr/bin/time -l logs
# usage: run_part8.sh <run-number>     (call twice for the two warm runs)
set -e
HERE=${0:A:h}/..; PAGES=$HERE/pages; N=$1
ITEMS=(ru-plain=$PAGES/ru-plain.pdf ru-table=$PAGES/ru-table.pdf ru-poor=$PAGES/ru-poor.pdf ru-verypoor=$PAGES/ru-verypoor.pdf
  mix=$PAGES/mix.pdf kk=$PAGES/kk.pdf dense=$PAGES/dense.pdf blank=$PAGES/blank.pdf kk-small=$PAGES/kk-small.pdf ru-kk-mix=$PAGES/ru-kk-mix.pdf
  photo=$PAGES/photo.jpg photo-pdf=$PAGES/photo-pdf.pdf stamp=$PAGES/stamp.pdf serif=$PAGES/serif.pdf mono=$PAGES/mono.pdf narrow=$PAGES/narrow.pdf
  multi-p3=$PAGES/multi.pdf#3 multi-p4=$PAGES/multi.pdf#4 multi-p5=$PAGES/multi.pdf#5 multi-p6=$PAGES/multi.pdf#6
  ru-kk-lines=$PAGES/ru-kk-lines.pdf ru-kk-names=$PAGES/ru-kk-names.pdf kk-ru-mixed=$PAGES/kk-ru-mixed.pdf no-text=$PAGES/no-text.png)
for ROUTE in fine auto; do
  /usr/bin/time -l $PY_GRANITE -I $HERE/scripts/granite_reader2.py $WEIGHTS $RUNS/granite-$ROUTE-$N.json $ROUTE $PAGES/ru-plain.pdf $ITEMS \
    > $LOGS/granite-$ROUTE-$N.out 2> $LOGS/granite-$ROUTE-$N.time
done
FILES=(); for f in ru-plain ru-table ru-poor ru-verypoor mix kk dense blank kk-small ru-kk-mix photo-pdf stamp serif mono narrow multi ru-kk-lines ru-kk-names kk-ru-mixed; do FILES+=($PAGES/$f.pdf); done
FILES+=($PAGES/photo.jpg $PAGES/no-text.png)
HF_HUB_CACHE=$HOME/.cache/huggingface/hub HF_HUB_OFFLINE=1 /usr/bin/time -l $PY_DOCLING -I $HERE/scripts/ocr_reader2.py $WORKER $RUNS/ocr-current-$N.json $PAGES/ru-plain.pdf $FILES \
  > $LOGS/ocr-current-$N.out 2> $LOGS/ocr-current-$N.time
