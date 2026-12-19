# HIMANSHU BOTHOST — portable hosting and backup setup

## Start command

Use `python main.py` on a Python 3.11+ host. Install dependencies with `pip install -r requirements.txt`.

## Required environment variables

- `BOT_TOKEN`: a fresh Telegram bot token from BotFather.
- `OWNER_ID`: numeric Telegram user ID of the owner.

## Automatic off-host backups

- `OWNER_BACKUP_AUTO=true` (default): create a complete ZIP and send it to the owner by Telegram.
- `OWNER_BACKUP_INTERVAL_H=24` (default): owner delivery interval in hours.
- `GITHUB_TOKEN`: GitHub Personal Access Token with access to the backup repository.
- `GITHUB_REPO`: private repository in `owner/repository` format.
- `GITHUB_BRANCH=main` (optional).
- `GITHUB_AUTO_INTERVAL_MIN=1440` (default): GitHub snapshot interval in minutes.
- Fine-grained GitHub tokens need access to the configured repository and **Contents: Read and write** permission (Metadata read is normally granted automatically). Classic tokens for private repositories need the `repo` scope.
- `GITHUB_BRANCH` must name a writable branch. If it does not exist, the bot creates it from the repository default branch; the token must be allowed to create refs. A protected branch may reject writes even when the token can read the repository.

On upload failures, the bot reports the failed stage and GitHub's HTTP status/message without printing the token. Common causes are an invalid `owner/repository`, inaccessible private repository, missing Contents write permission, branch protection, or exhausted API rate limit.

The owner ZIP includes `storage/` and `sandbox/`, with a restore manifest. Stop the application before restoring; extract both folders into the new project root, then restart. Set `BOT_TOKEN`, `OWNER_ID`, and GitHub credentials again as environment variables. Keep the GitHub backup repository private because hosted-bot data may contain user-provided files and configuration.

The owner must open the bot and send `/start` at least once so Telegram permits the bot to send the backup in a private chat.

## Hosting portability note

The application does not rely on a provider-specific scheduler. Its in-process scheduler performs owner backups while the bot process is running. For ephemeral hosts, configure GitHub backup as well: local files on an ephemeral disk can disappear after a restart or redeploy. A host that sleeps or stops the process cannot run an in-process 24-hour job while stopped.

## Build log supplied for this update

The supplied Railway JSON contains a successful Nixpacks dependency installation and image export. It does not contain a runtime start traceback, so it cannot identify a post-deploy Python exception. If the service still exits after deployment, provide the Railway Deploy/Runtime logs (not only Build logs).


## Railway persistent volume

Attach a Railway Volume mounted at `/app/storage` and set `STORAGE_PATH=/app/storage`. The application keeps the legacy filename `data/panel_db.json` under this volume so prior data can be carried forward. Configure one replica when using the JSON database; this implementation cannot provide distributed locking across independent Railway replicas. Set `BOT_TOKEN`, `OWNER_ID`, and GitHub values as Railway variables, never in source.

Admin Import/Export accepts validated JSON and merges by user ID by default. It preserves a pre-import safety copy and rejects invalid files. GitHub versions of the panel database are in `github-backups/database/versions/`; latest is `github-backups/database/latest/database.json`. Scheduled snapshots do not run after the service is stopped and are not per-user-write replication.
