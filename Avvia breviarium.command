#!/bin/zsh
set -e
cd -- "${0:A:h}"
if [[ ! -x runtime/venv/bin/python ]]; then
  print 'Apri prima Installa componenti.command nella cartella di breviarium.'
  exit 1
fi
exec runtime/venv/bin/python app.py --open-browser
