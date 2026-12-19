# Redeem Code / Credits update

- User-facing Coupon menu is now labelled **Redeem Code** and shows the current Credits balance.
- Redeem Code credits are stored separately in `credit_redeem_codes`; existing percentage/flat discount coupons remain intact for legacy plan checkout flows.
- Admin panel's former Coupons entry opens Redeem Code Manager. Admins create codes through a short wizard: Credits amount, total claims, and validity (`12h`, `7d`, or `lifetime`).
- Codes are generated automatically with a `CREDIT` prefix. Each user may redeem a code once; global claim limits and expiry are checked.
- Successful redemption credits the user's existing wallet through `panel_core.coin_credit`, with a per-user transaction reference to prevent duplicate credits, and records the redemption.
- Credits can be used through the existing plan purchase flow.
- Main user menu buttons now have matching emoji labels.

Validation: Python syntax compilation passed for `main.py`, `panel_core.py`, and `coupon_core.py`. Full Telegram/live integration tests were not run in this environment because dependencies are not all installed and outbound package installation is unavailable.
