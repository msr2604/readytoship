#!/bin/zsh
# run_ios.sh BENCH_DIR
B=$1; A=$B/apps/ios; O=$B/out/ios; mkdir -p $O; N=$B/tools/npm/node_modules; rm -f $O/exit.tsv
t() { local name=$1; shift; local s=$(perl -MTime::HiRes=time -e 'print time'); "$@" > $O/$name.txt 2>&1; local c=$?; printf '%s\t%s\t%.2f\n' $name $c $(perl -MTime::HiRes=time -e "print time-$s") >> $O/exit.tsv; }
for f in $A/*.ipa; do c=${${f:t}:r}
  t $c.readytoship uvx readytoship@0.6.3 check $f
  t $c.greenlight $B/box $B/tools/gl/greenlight ipa $f
  t $c.devsemih $B/box /bin/bash $B/tools/devsemih/scripts/inspect-ios-build.sh $f
  t $c.preflightios $B/box node $N/preflight-ios/dist/cli.js --ipa $f --format json
  t $c.rejectproof $B/box node $N/rejectproof/dist/index.js $f --json --no-network --all
done
