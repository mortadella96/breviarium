#!/bin/zsh
set -e
cd -- "${0:A:h}"
python_runner="$(command -v python3)"
if [[ -x /Library/Frameworks/Python.framework/Versions/3.15/bin/python3 ]]; then
  python_runner=/Library/Frameworks/Python.framework/Versions/3.15/bin/python3
fi
"$python_runner" -c 'import sys; assert sys.version_info >= (3, 11), "Installa Python 3.11 o successivo"'
if [[ ! -f runtime/paths.json ]]; then
  "$python_runner" install.py
fi
"$python_runner" install_quality.py
"$python_runner" validate_quality.py --activate
read -r '?Premi Invio per chiudere.'
