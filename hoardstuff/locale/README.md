# Translations

One folder per language. "Translations" in [the development guide](../../docs/development.md) says how to add one.

- Keep what is between `%(` and `)s`, or between `{{` and `}}` in a script's text, as it is. It can go anywhere in the sentence.
- `j F Y` and `j M Y` are the forms of a day, such as 5 March 2026 and 5 Mar 2026. Put the letters in your language's order, such as `j. F Y`. [What each letter means](https://docs.djangoproject.com/en/stable/ref/templates/builtins/#date).
- Leave a text empty to show it in English.
