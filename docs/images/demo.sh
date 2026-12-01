#!/bin/bash
# Recreates docs/images/demo.svg (needs asciinema 3 and node):
#   asciinema rec --cols 104 --rows 22 -c docs/images/demo.sh demo.cast
#   asciinema convert -f asciicast-v2 demo.cast demo-v2.cast
#   npx svg-term-cli@2.1.1 --in demo-v2.cast --out docs/images/demo.svg --window --width 104 --height 21 --padding 12
# Expects element.apk (Element 1.6.62 from F-Droid) in the current folder.

type_cmd() { printf '\033[1;32m$\033[0m '; for ((i=0;i<${#1};i++)); do printf '%s' "${1:i:1}"; sleep 0.04; done; sleep 0.4; echo; }
sleep 0.5
type_cmd "readytoship check element.apk --as-of 2026-11-30 --only target-api,16kb-pages,large-screens"
readytoship check element.apk --as-of 2026-11-30 --only target-api,16kb-pages,large-screens
sleep 3
