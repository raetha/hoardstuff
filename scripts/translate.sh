#!/usr/bin/env bash
# Collects all text for translation, and compiles the translations. Needs GNU gettext.
#
#   bash scripts/translate.sh de      # starts German, or brings it up to date
#   bash scripts/translate.sh         # brings every language up to date
#
# Translate the .po files this writes in hoardstuff/locale, then run it again to try them.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
manage=("$PWD/.venv/bin/python" "$PWD/manage.py")
cd hoardstuff

languages=()
if (($#)); then
    for language in "$@"; do languages+=(--locale "$language"); done
elif compgen -G "locale/*/LC_MESSAGES" > /dev/null; then
    languages=(--all)
fi
if ((${#languages[@]})); then
    "${manage[@]}" makemessages "${languages[@]}" --extension html,txt,py --ignore "packages/included/*" --add-location file
    "${manage[@]}" makemessages "${languages[@]}" --domain djangojs --ignore "vendor/*" --ignore "packages/included/*" --add-location file
fi
"${manage[@]}" compilemessages
