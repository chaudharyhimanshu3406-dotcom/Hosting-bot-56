HIMANSHU BОTHOST — UPDATE REPORT

Applied in main.py:
1. Disabled the legacy CAPTCHA gate. /start now proceeds directly to required-channel membership verification; the main menu is shown only after all configured required channels are joined and verified.
2. Updated fresh-install required-channel defaults to:
   - @HIMANSHU_OFFICIAL_3
   - @hwkwksns
   Existing saved channel settings remain authoritative and can still be managed from the admin channel settings.
3. Changed user-facing plan list and plan detail pricing to show Credits instead of rupees. Built-in plan credit prices remain Starter 20, Basic 50, Pro 99, Enterprise 150, Lifetime 199.
4. Added a Buy Credits flow to the existing Wallet menu. User enters an INR amount, pays using configured QR/UPI, submits a screenshot and UTR, and the request is sent to payment reviewers.
5. Credit purchase requests are not auto-credited. When an authorized admin approves a request, the bot asks that admin to enter the exact credit amount. Credits are added once, the payment is marked approved, and the user receives the new balance.
6. Existing referral rewards and plan purchases continue using the existing wallet/coin ledger.

Validation:
- main.py passed Python syntax compilation.
- Bundled full regression test run did not complete within the execution window; Telegram live integration was not tested.

Not implemented in this update:
- An unrestricted interactive shell/Termux terminal was not added. A multi-user hosting panel should not expose arbitrary server shell commands to bot users. The existing per-bot Start/Stop, Live Logs, Install Package, Env Vars, and Cron controls remain available.
