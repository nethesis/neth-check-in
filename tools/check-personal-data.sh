#!/bin/sh
# Refuse a commit that adds personal data. Install as a pre-commit hook:
#   ln -s ../../tools/check-personal-data.sh .git/hooks/pre-commit
# Blocks data files by path and any email address outside the example.com,
# example.org and example.net domains (used by all tests and documents).
fail=0
paths=$(git diff --cached --name-only --diff-filter=AM)
bad=$(printf '%s\n' "$paths" | grep -E '^data/|^[^/]+\.(csv|sql|json)$|(^|/)auth\.key$|\.key$|(^|/)\.env$')
if [ -n "$bad" ]; then
    echo "personal data check: these files must not be committed:" >&2
    printf '  %s\n' $bad >&2
    fail=1
fi
emails=$(git diff --cached -U0 --diff-filter=AM | grep -E '^\+[^+]' |
    grep -ioE '[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}' |
    grep -viE '@([a-z0-9-]+\.)*example\.(com|org|net)$' | sort -u)
if [ -n "$emails" ]; then
    echo "personal data check: real-looking email addresses in the staged changes:" >&2
    printf '  %s\n' $emails >&2
    echo "Use addresses under example.com, example.org or example.net." >&2
    fail=1
fi
exit $fail
