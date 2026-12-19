"""Static regression checks for the requested final bot updates."""
import ast
from pathlib import Path

SOURCE = Path(__file__).with_name("main.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)
FUNCTIONS = {n.name: n for n in TREE.body if isinstance(n, ast.FunctionDef)}


def segment(name):
    return ast.get_source_segment(SOURCE, FUNCTIONS[name])


def test_captcha_is_removed_and_channel_verification_remains():
    assert "def _gen_captcha_image" not in SOURCE
    assert 'startswith("verify_")' not in SOURCE
    assert 'callback_data="channel_verify_check"' in SOURCE
    assert "def require_channel_membership" in SOURCE
    assert "_mark_verified(uid)" in segment("cb_group_verify")


def test_free_trial_is_not_exposed_to_users_or_admins():
    assert 'callback_data="menu_trial"' not in SOURCE
    assert 'callback_data="adm_pcfg_trial"' not in SOURCE
    assert "Claim Free Trial" not in SOURCE


def test_buy_credits_is_a_main_menu_item_and_wallet_has_no_topup_button():
    assert 'callback_data="menu_buy_credits"' in segment("main_menu_kb")
    wallet = segment("render_wallet")
    assert 'callback_data="wallet_topup"' not in wallet


def test_credit_rate_and_qr_are_admin_editable():
    assert 'callback_data="adm_credit_rate"' in SOURCE
    assert '"await_credit_rate"' in segment("on_text")
    assert '"await_payment_qr_upload"' in SOURCE
    assert "payment_qr.png" in segment("_topup_show_payment")


def test_payment_approval_uses_admin_entered_credits_and_rejection_reason():
    assert "math.isfinite(credits)" in segment("_handle_admin_credit_amount")
    assert "await_payment_reject_reason" in segment("on_text")
    assert '"rejection_reason"' in segment("_handle_payment_reject_reason")


def test_referral_reward_is_admin_editable():
    assert '"await_adm_ref_reward"' in segment("on_text")
    assert '"referral_reward_amount"' in segment("_ref_process")
    assert "slot_bonus=1" not in segment("get_or_create_user")
    assert "_ref_process(uid, referrer)" in segment("_mark_verified")
