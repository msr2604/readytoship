#!/bin/bash
# Recreates docs/images/demo.svg (needs asciinema 3 and node):
#   asciinema rec --cols 104 --rows 52 -c docs/images/demo.sh demo.cast
#   asciinema convert -f asciicast-v2 demo.cast demo-v2.cast
#   then merge output events that share a timestamp and set width 104 / height 52 in the header
#   (svg-term keeps only the first of same-time events)
#   npx svg-term-cli@2.1.1 --in demo-v2.cast --out docs/images/demo.svg --window --width 104 --height 51 --padding 12
# Expects element.apk (Element 1.6.62 from F-Droid) in the current folder.

type_cmd() { printf '\033[1;32m$\033[0m '; for ((i=0;i<${#1};i++)); do printf '%s' "${1:i:1}"; sleep 0.04; done; sleep 0.4; echo; }
sleep 0.5
type_cmd "readytoship check element.apk"
readytoship check element.apk
sleep 12  # the finished report stays on screen; keep the final pause when re-rendering
