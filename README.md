# HIMANSHU BOTHOST — Setup and Backup Guide

## Install and run

Use Python 3.11 or newer. Install dependencies and start the bot:

```bash
pip install -r requirements.txt
python main.py
```

Required environment variables are `BOT_TOKEN` (Telegram BotFather token) and `OWNER_ID` (numeric Telegram user ID). Referral reward is configured from **Admin Panel → Referral System → Set Reward Credits**; reward is paid only to the referrer after the new user completes the configured channel-verification flow.

## Database backup settings

Manual download: open **Admin Panel → Settings → 📦 Database Backup**. The bot sends the complete ZIP to the authorized owner chat. The ZIP contains `storage/`, `sandbox/`, users, balances, transactions, referral records, settings, hosted-bot files and a restore manifest. Secrets such as the GitHub token are intentionally omitted and must be supplied again through environment variables.

Automatic Owner delivery is enabled by default. It sends a ZIP directly to `OWNER_ID` every 24 hours while the bot process is running. `OWNER_BACKUP_AUTO=false` disables this; `OWNER_BACKUP_INTERVAL_H=24` changes its interval (hours). Successful-delivery time is persisted so restart does not reset the due time; failed attempts are logged and retried, and the Owner is notified when possible.

The same daily Owner ZIP is also uploaded to the configured GitHub repository as `backups/owner-<UTC timestamp>.zip` and `backups/owner-latest.zip`; an immutable timestamped copy is created before updating the latest reference. GitHub snapshots are separately enabled when `GITHUB_TOKEN` and `GITHUB_REPO` (`owner/repository`, preferably private) are configured. Optional `GITHUB_BRANCH` defaults to `main`; `GITHUB_AUTO_INTERVAL_MIN` defaults to 1440. Fine-grained tokens require repository access plus **Contents: Read and write**; classic tokens for private repos need `repo`. The selected branch must be writable (the bot attempts to create a missing branch from the default branch). GitHub success time is persisted and the scheduler checks at one-minute intervals rather than relying on a timer that sleeps for the full day. Local host storage still needs to be persistent: GitHub snapshots are recovery copies, not a live database.

## Restore

For a downloaded ZIP, stop the bot, keep a copy of the existing `storage/` and `sandbox/`, then extract those two folders into the project root and restart with required secrets configured. For GitHub restore, use the existing Admin GitHub restore action. Restore refuses an archive older than the current local DB and does not overwrite populated local data unless explicit overwrite is requested via the restore function. Always take a fresh backup before a manual restore.

The project tests are run with `pytest -q`. Telegram delivery and GitHub API uploads require real credentials/repository access and are not testable in an offline test run.

## Telegram 409 polling conflict

Only one running process may poll a given `BOT_TOKEN` with `getUpdates`. A Telegram 409 conflict means another deployment/process is polling the same token. This build recognizes the conflict, alerts the Owner once per conflict streak, and waits 60 seconds between retries so Railway does not receive rapid error/restart-like loops. This cannot terminate a competing process on another service: set the Railway service to one replica and stop any old deployment, duplicate Railway service, VPS, or local copy using the same token.


## Persistent database and safe import/merge

All writes use an atomic JSON replacement. `STORAGE_PATH` selects the durable storage root; the database remains at `$STORAGE_PATH/data/panel_db.json` to preserve compatibility with existing installations. On Railway, create and attach a persistent Volume mounted at `/app/storage`, then set `STORAGE_PATH=/app/storage`. Mount the volume before deploying; a container filesystem alone is not persistent. Use one Railway replica for the JSON-file database—local locks cannot coordinate multiple machines.

The Admin Panel → Import/Export → Import DB accepts a JSON file, validates its root and core collections, saves a safety copy, then performs an additive merge by Telegram user ID. Existing records and non-empty balances/fields are not overwritten; list histories are deduplicated. Invalid JSON is rejected without changing the current database. Full exports remain available from the existing admin controls.

GitHub backup uses `GITHUB_TOKEN`, `GITHUB_REPO` (`owner/repository`) and `GITHUB_BRANCH` (default `main`). On every scheduled/manual GitHub snapshot, a timestamped database JSON is written under `github-backups/database/versions/` and the current copy at `github-backups/database/latest/database.json`; the existing full `backups/latest.tar.gz` snapshot is retained. Backups happen on the configured interval (default 24 hours), not on every individual user write. Keep the repository private: database contents can include sensitive user and bot data. A GitHub token must have repository Contents read/write access.

Do not assume that remote recovery happened: a startup restore is only possible when GitHub is configured and a suitable backup exists; existing non-empty local data is protected. On initial restore from an empty local store, preserve a separate copy first.

### Environment variables

- `BOT_TOKEN` (required; `MAIN_BOT_TOKEN` and `TELEGRAM_BOT_TOKEN` are compatibility aliases; no token is embedded in source).
- `OWNER_ID` (optional numeric Telegram owner ID; first-user claim is enabled if omitted).
- `STORAGE_PATH` (persistent storage root; Railway: `/app/storage`).
- `GITHUB_TOKEN`, `GITHUB_REPO`, `GITHUB_BRANCH` (GitHub backups).
- `GITHUB_AUTO_INTERVAL_MIN` (default `1440`).
- `OWNER_BACKUP_AUTO` (default `true`), `OWNER_BACKUP_INTERVAL_H` (default `24`).

If the repository's previous embedded Telegram token was ever active, revoke/rotate it in BotFather and configure the replacement only as `BOT_TOKEN`.
