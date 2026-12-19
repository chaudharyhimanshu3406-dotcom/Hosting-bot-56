# HIMANSHU BotHost — Final Patch Notes

This update is based on the uploaded `HIMANSHU_BOTHOST_CREDITS_ONLY_FINAL.zip` source. Existing hosting, plan, wallet, redeem-code, referral, admin, and deployment files were retained.

## Changes

- Removed the CAPTCHA/human-verification flow and its image/button handlers.
- Kept Force Join verification. Every configured channel is shown with its current joined/not-joined status; the main menu is shown only after membership verification. `/menu` also checks Force Join.
- Removed the Free Trial user menu, claim action, admin plan-editor controls, and runtime trial plan. The default Free plan continues to provide one bot slot to a new user.
- Added a separate **Buy Credits** item at the top of the main menu. Removed the old Buy Credits buttons from the Wallet and Redeem Code screens.
- Set the default credit conversion to the existing configured default of ₹10 = 20 Credits. The displayed conversion follows the saved rate.
- Added an admin-editable credit rate in Payment QR Manager.
- Kept QR upload/replace/remove and enabled payment-approver admins to manage the payment QR.
- Credit purchase flow collects INR amount, displays the current rate and QR, then collects screenshot and UTR. Duplicate UTR submissions are blocked.
- Admin approval asks for the final Credits amount before crediting the user's wallet. Added the missing `math` import used by the amount validator.
- Payment rejection now requires an admin-written reason and sends that reason to the user.
- Referral rewards remain paid in Credits; the admin can edit the Credits-per-referral amount. Duplicate referral rewards for the same new user are blocked by the existing referral ledger.

## Checks performed

- `main.py`, `panel_core.py`, and test files pass Python syntax compilation.
- Existing top-up static regression checks pass.
- 35 `panel_core` unit tests pass.
- Added static regression checks for CAPTCHA removal, Force Join, Free Trial removal, the new Buy Credits menu, editable QR/rate, rejection reasons, and referral reward editing; all pass.

The full Telegram runtime was not started here because it requires the deployment's bot token, installed dependencies, and live Telegram access. Configure the bot token and deploy as usual.
