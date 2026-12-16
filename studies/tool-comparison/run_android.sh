#!/bin/zsh
# run_android.sh BENCH_DIR  - runs every tool on every Android app; keeps raw output and exit codes
B=$1; A=$B/apps/android; O=$B/out/android; mkdir -p $O; N=$B/tools/npm/node_modules
t() { local name=$1; shift; local s=$(perl -MTime::HiRes=time -e 'print time'); "$@" > $O/$name.txt 2>&1; local c=$?; printf '%s\t%s\t%.2f\n' $name $c $(perl -MTime::HiRes=time -e "print time-$s") >> $O/exit.tsv; }
rm -f $O/exit.tsv
for f in $A/*.apk; do c=${${f:t}:r}
  t $c.readytoship.apk uvx readytoship@0.6.3 check $A/$c.apk
  t $c.readytoship.aab uvx readytoship@0.6.3 check $A/$c.aab
  t $c.greenlight.apk $B/box $B/tools/gl/greenlight playscan --apk $A/$c.apk --format json
  t $c.greenlight.aab $B/box $B/tools/gl/greenlight playscan --aab $A/$c.aab --format json
  t $c.devsemih.apk $B/box /bin/bash $B/tools/devsemih/scripts/inspect-android-build.sh $A/$c.apk
  t $c.devsemih.aab $B/box /bin/bash $B/tools/devsemih/scripts/inspect-android-build.sh $A/$c.aab
  t $c.playpreflight.apk $B/box node $N/play-preflight/dist/cli.js check --apk $A/$c.apk --offline --json
  t $c.gpc.aab $B/box node $N/@gpc-cli/cli/dist/bin.js preflight $A/$c.aab --json
  t $c.aac.apk $B/box $B/tools/aac/apk-alignment-checker -json $A/$c.apk
done
