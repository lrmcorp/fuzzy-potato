#!/bin/bash
# mac-cleanup.sh — safe junk cleanup + review of files not opened in 6 months.
#
# Usage:
#   bash mac-cleanup.sh            # DRY RUN: shows what would be removed, deletes nothing
#   bash mac-cleanup.sh --apply    # actually cleans junk; old files go to the Trash (recoverable)
#
# Old personal files are never permanently deleted: they are moved to the Trash,
# so you can look through them and restore anything before emptying it.

set -u
APPLY=0
[ "${1:-}" = "--apply" ] && APPLY=1
DAYS=180
REPORT="$HOME/Desktop/old-files-$(date +%Y%m%d).txt"

say()  { printf '\n\033[1m%s\033[0m\n' "$1"; }
size() { du -sh "$1" 2>/dev/null | cut -f1; }

clean_dir() {  # empties a directory's contents, keeps the directory itself
  local d="$1"
  [ -d "$d" ] || return
  printf '  %-60s %s\n' "$d" "$(size "$d")"
  [ $APPLY -eq 1 ] && find "$d" -mindepth 1 -maxdepth 1 -exec rm -rf {} + 2>/dev/null
}

[ $APPLY -eq 0 ] && echo ">>> DRY RUN — nothing will be deleted. Re-run with --apply to clean."

say "1. User caches and logs"
clean_dir "$HOME/Library/Caches"
clean_dir "$HOME/Library/Logs"

say "2. Developer junk (if present)"
clean_dir "$HOME/Library/Developer/Xcode/DerivedData"
clean_dir "$HOME/Library/Developer/Xcode/Archives"
clean_dir "$HOME/Library/Developer/CoreSimulator/Caches"
clean_dir "$HOME/.npm/_cacache"
clean_dir "$HOME/Library/Caches/pip"
clean_dir "$HOME/Library/Caches/Homebrew"
if command -v brew >/dev/null; then
  echo "  Homebrew: old versions"
  [ $APPLY -eq 1 ] && brew cleanup -s --prune=all >/dev/null 2>&1
fi

say "3. Trash"
clean_dir "$HOME/.Trash"

say "4. Files in Downloads, Desktop and Documents not opened in the last 6 months"
# macOS's "Last Opened" date (Spotlight) is used, falling back to modification time.
: > "$REPORT"
CUTOFF=$(date -v-${DAYS}d +%s)
for dir in "$HOME/Downloads" "$HOME/Desktop" "$HOME/Documents"; do
  [ -d "$dir" ] || continue
  find "$dir" -type f ! -name '.*' ! -path '*/.git/*' ! -path '*.app/*' 2>/dev/null |
  while IFS= read -r f; do
    [ "$f" = "$REPORT" ] && continue
    used=$(mdls -raw -name kMDItemLastUsedDate "$f" 2>/dev/null)
    if [ -n "$used" ] && [ "$used" != "(null)" ]; then
      ts=$(date -j -f "%Y-%m-%d %H:%M:%S %z" "$used" +%s 2>/dev/null || echo 0)
    else
      ts=$(stat -f %m "$f")
    fi
    [ "$ts" -lt "$CUTOFF" ] && printf '%s\t%s\n' "$(size "$f")" "$f" >> "$REPORT"
  done
done
COUNT=$(wc -l < "$REPORT" | tr -d ' ')
echo "  $COUNT old files found — full list: $REPORT"

if [ $APPLY -eq 1 ] && [ "$COUNT" -gt 0 ]; then
  read -r -p "  Move these $COUNT files to the Trash? [y/N] " ans
  if [ "$ans" = "y" ] || [ "$ans" = "Y" ]; then
    cut -f2- "$REPORT" | while IFS= read -r f; do
      [ -e "$f" ] && mv "$f" "$HOME/.Trash/" 2>/dev/null
    done
    echo "  Moved to Trash. Check it, then empty it when you're sure."
  fi
fi

say "Done. Free space now:"
df -h / | tail -1
