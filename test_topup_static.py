"""Static regression checks for the Wallet Top-Up flow (runtime Telegram integration requires mocks)."""
from pathlib import Path
import ast

SOURCE = Path(__file__).with_name("main.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)
FUNCTIONS = {n.name: n for n in TREE.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

def test_amount_screenshot_utr_flow_present():
    assert '"await_topup_amount"' in SOURCE
    assert '"await_topup_screenshot"' in SOURCE
    assert '"await_topup_utr"' in SOURCE
    assert 'screenshot_file_id' in SOURCE
    assert '"utr": utr' in SOURCE

def test_duplicate_utr_guard_present():
    assert 'This UTR has already been submitted.' in SOURCE
    assert 'utr.lower()' in SOURCE

def test_wallet_topup_approval_is_status_guarded_and_credits_once_path():
    fn = FUNCTIONS["_action_payment_approve_locked"]
    text = ast.get_source_segment(SOURCE, fn)
    assert 'pay2.get("status") != "pending"' in text
    # credit now goes through the idempotent coin ledger (key = payment id) instead of a raw wallet write
    assert 'pcore.coin_credit(d, pay2.get("uid"), _coins, "topup", ref_id=pid' in text
    assert 'u["wallet"] =' not in text
    assert 'pay2["status"] = "approved"' in text

def test_topup_admin_auth_guard_exists():
    fn = FUNCTIONS["_action_payment_approve_locked"]
    text = ast.get_source_segment(SOURCE, fn)
    assert 'admin_only_call(call, "approve_payment")' in text


def test_payment_status_history_rendered():
    text = ast.get_source_segment(SOURCE, FUNCTIONS["render_adm_payments"])
    for status in ("pending", "approved", "rejected"):
        assert status in text
