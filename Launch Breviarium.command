#!/bin/zsh
set -e
cd -- "${0:A:h}"
if [[ ! -x runtime/venv/bin/python ]]; then
  print 'Open Install components.command in the Breviarium folder first.'
  exit 1
fi
exec runtime/venv/bin/python app.py --open-browser
