# Update and Verification Report

## Implemented

- From the supplied Railway logs, identified Telegram API 409 `terminated by other getUpdates request` (duplicate poller), not a Python traceback. The panel now recognizes this condition, alerts the Owner once per conflict streak, and backs off for 60 seconds while remaining alive. A competing process using the same token must still be stopped externally; the panel cannot stop a remote duplicate.

- Referral rewards are now Credits-only and referrer-only; reward registration is triggered after successful verification, with persisted claim checks against self-referrals and repeats. No Bot Slot bonus is generated.
- Added the user-facing **🏆 Top Referrer** menu entry and Top 10 successful-referral leaderboard, ranked by referral count with username/name/ID fallbacks.
- Added **📦 Database Backup** in Admin Settings, reusing the complete ZIP delivery flow and owner authorization.
- Complete ZIP creation snapshots storage and sandbox under the database lock, removes saved credential fields, and validates the ZIP before delivery.
- The exact ZIP delivered to the Owner is also uploaded to GitHub as a timestamped snapshot and a latest copy; the snapshot is uploaded first and prior backups are retained.
- Fixed branch auto-creation to verify GitHub's actual response (it previously reported success even if branch creation failed). Content API writes now retry one SHA conflict, report per-stage HTTP/API diagnostics, redact the token, and upload the immutable snapshot before changing `latest`. Scheduled GitHub snapshots persist the last successful upload timestamp and check every minute, so restart does not reset the schedule. Restore stages and validates archive members, rejects unsafe paths, refuses older or undated archives when local DB exists, and rolls back failed directory replacement.
- Added the deployment/backup/restore README.

## Tests run

- Python compilation of `main.py` and `panel_core.py`: passed.
- Command `pytest -q test_panel_integration.py::BackupTests test_panel_integration.py::ReferralTests test_panel_core.py test_topup_static.py test_requested_updates.py`: **56 passed** (one Python tarfile deprecation warning).
- Command `python3 -m py_compile main.py panel_core.py`: passed.
- Full suite `pytest -q`: **75 passed, 14 failed**. The failures are in stale pre-existing purchase/top-up/trial/coupon tests; they expect coupon/trial symbols/data absent from this uploaded source and credit-rate values that contradict the current configured behavior. Requested referral and backup tests pass separately.
- Updated the supplied integration fixture to tolerate the absent optional coupon module and updated referral assertions to the requested verification-gated, Credits-only behavior. Fourteen unrelated legacy tests remain failing because they expect coupon/trial symbols or older top-up behavior not present in this uploaded source.
- Local ZIP creation, archive integrity/content, saved-token redaction, refusal to restore an older backup, and GitHub owner-ZIP upload path/order (mocked API calls) were exercised. Live Telegram Owner delivery and authenticated GitHub API upload/restore were not exercised; those require valid credentials, a reachable owner chat, and configured repository access.

## Deployment variables

`BOT_TOKEN`, `OWNER_ID`; optionally `OWNER_BACKUP_AUTO`, `OWNER_BACKUP_INTERVAL_H`, `GITHUB_TOKEN`, `GITHUB_REPO`, `GITHUB_BRANCH`, and `GITHUB_AUTO_INTERVAL_MIN`. See `README.md` and `DEPLOYMENT_BACKUP_SETUP.md`.
