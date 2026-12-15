#!/bin/bash
# Recreates docs/images/demo.svg. Needs uv and node, and element.apk (Element 1.6.62 from
# F-Droid) in the current folder:
#   uvx asciinema@2.4.0 rec --cols 104 --rows 28 -c docs/images/demo.sh demo.cast
#   npx svg-term-cli@2.1.1 --in demo.cast --out docs/images/demo.svg --window --width 104 --height 27 --padding 12
# svg-term keeps only the first of several events with the same time, so each line is printed
# a moment after the one before it.

command="readytoship check element.apk --only target-api,large-screens,16kb-pages"
printf '\033[1;32m$\033[0m '
for ((i = 0; i < ${#command}; i++)); do printf '%s' "${command:i:1}"; sleep 0.04; done
sleep 0.4
echo
$command | while IFS= read -r line; do printf '%s\n' "$line"; sleep 0.03; done
sleep 12 # the finished report stays on screen
echo     # the recording ends at the last output, so without this the pause is lost
