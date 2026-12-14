#!/bin/bash
# RVA Burlesque - update job.
# Runs the shared pipeline (scrape, merge, geocode, feeds, health), then
# commits and pushes site/data if anything changed.

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
LOG_FILE="$PROJECT_DIR/logs/update.log"
DATA_FILES=(
    site/data/events.json
    site/data/venues.json
    site/data/calendar.ics
    site/data/feed.xml
    site/data/health.json
)

# shellcheck disable=SC1091
source "$SCRIPT_DIR/notify.sh"

cleanup() {
    # Scraper subprocesses leave the agent-browser daemon + headless Chromium running
    command -v agent-browser >/dev/null 2>&1 && agent-browser close >/dev/null 2>&1 || true
}
trap cleanup EXIT

mkdir -p "$(dirname "$LOG_FILE")"
cd "$PROJECT_DIR"

echo "$(date '+%Y-%m-%d %H:%M:%S') - Starting update" >> "$LOG_FILE"

if ! python3 "$SCRIPT_DIR/run_pipeline.py" >> "$LOG_FILE" 2>&1; then
    echo "$(date '+%Y-%m-%d %H:%M:%S') - Pipeline failed, keeping previous data" >> "$LOG_FILE"
    notify_error "RVA Burlesque" "Update pipeline failed" "$LOG_FILE"
    exit 1
fi

if [ -d .git ]; then
    git add -- "${DATA_FILES[@]}"
    if ! git diff --cached --quiet -- "${DATA_FILES[@]}"; then
        git commit -m "Update events $(date '+%Y-%m-%d')" -- "${DATA_FILES[@]}" >> "$LOG_FILE" 2>&1
        if git remote -v | grep -q origin; then
            git pull --rebase --autostash origin main >> "$LOG_FILE" 2>&1 || true
            if ! git push origin main >> "$LOG_FILE" 2>&1; then
                notify_error "RVA Burlesque" "git push failed" "$LOG_FILE"
            fi
        fi
        echo "$(date '+%Y-%m-%d %H:%M:%S') - Committed and pushed" >> "$LOG_FILE"
    else
        echo "$(date '+%Y-%m-%d %H:%M:%S') - No changes to commit" >> "$LOG_FILE"
    fi
fi

echo "Done."
