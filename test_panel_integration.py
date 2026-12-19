"""Integration tests: imports the REAL main.py inside a throw-away copy of the project
(so your storage/ data is never touched) with a fake Telegram bot, then drives the real
purchase / trial / expiry / reminder / top-up / referral / start-gate code paths.

If the 'telebot' package is not installed the test installs light stubs for the third-party
modules; with the real packages installed it uses them (only the network object is faked)."""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import types as _t
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SRC = Path(__file__).resolve().parent


def _install_stubs_if_needed():
    try:
        import telebot, apscheduler, github  # noqa
        return
    except ImportError:
        pass
    class _Any:
        def __init__(self, *a, **k): pass
        def __getattr__(self, n): return _Any()
        def __call__(self, *a, **k): return _Any()
    tb = _t.ModuleType("telebot")
    class Markup:
        def __init__(self, *a, **k): self.keyboard = []
        def add(self, *b, **k): self.keyboard.append(b); return self
        def row(self, *b): self.keyboard.append(b); return self
    class Button:
        def __init__(self, text="", *a, **k): self.text = text; self.callback_data = k.get("callback_data")
        def to_dict(self): return {"text": self.text}
    types_m = _t.ModuleType("telebot.types")
    for n in ("InlineKeyboardMarkup", "ReplyKeyboardMarkup"):
        setattr(types_m, n, Markup)
    for n in ("InlineKeyboardButton", "KeyboardButton"):
        setattr(types_m, n, Button)
    for n in ("Message", "CallbackQuery", "User", "Update", "BotCommand", "InputFile", "ReplyKeyboardRemove", "ForceReply",
              "InputMediaPhoto", "InputMediaDocument", "LinkPreviewOptions", "ReactionTypeEmoji", "ChatMember"):
        setattr(types_m, n, type(n, (), {}))
    ah = _t.ModuleType("telebot.apihelper")
    class ApiTelegramException(Exception): pass
    ah.ApiTelegramException = ApiTelegramException
    class TeleBot(_Any):
        def message_handler(self, *a, **k): return lambda f: f
        callback_query_handler = message_handler
        my_chat_member_handler = chat_member_handler = channel_post_handler = message_handler
    tb.TeleBot, tb.types, tb.apihelper = TeleBot, types_m, ah
    sys.modules.update({"telebot": tb, "telebot.types": types_m, "telebot.apihelper": ah})
    for name in ("apscheduler", "apscheduler.schedulers", "apscheduler.schedulers.background", "github"):
        m = _t.ModuleType(name); m.__getattr__ = lambda n: _Any(); sys.modules[name] = m


class FakeBot:
    def __init__(self): self.sent = []
    def send_message(self, chat_id, text="", **k):
        self.sent.append((int(chat_id), str(text))); return _t.SimpleNamespace(message_id=1, chat=_t.SimpleNamespace(id=chat_id))
    def reply_to(self, m, text="", **k): return self.send_message(m.chat.id, text)
    def __getattr__(self, n): return lambda *a, **k: _t.SimpleNamespace(message_id=1, username="testbot")
    def texts(self, uid): return [t for u, t in self.sent if u == uid]


class FakeProc:
    def __init__(self): self.killed = False; self.stdout = None
    def poll(self): return None if not self.killed else 0
    def wait(self, timeout=None): self.killed = True; return 0
    def terminate(self): self.killed = True
    pid = 99999


def call_for(uid):
    c = _t.SimpleNamespace()
    c.from_user = _t.SimpleNamespace(id=uid, username="u%d" % uid, first_name="U%d" % uid)
    c.message = _t.SimpleNamespace(chat=_t.SimpleNamespace(id=uid), message_id=5, content_type="text")
    c.id = "cb"; c.data = ""
    return c


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _install_stubs_if_needed()
        cls.tmp = tempfile.mkdtemp(prefix="panel_it_")
        for f in ("main.py", "coupon_core.py", "panel_core.py", "payment_qr.png"):
            if (SRC / f).exists():
                shutil.copy(SRC / f, cls.tmp)
        os.environ["BOT_TOKEN"] = "123456:TESTTOKEN"
        os.environ["OWNER_ID"] = "1"
        spec = importlib.util.spec_from_file_location("panel_main_under_test", Path(cls.tmp) / "main.py")
        cls.m = importlib.util.module_from_spec(spec)
        sys.modules["panel_main_under_test"] = cls.m
        spec.loader.exec_module(cls.m)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        m = self.m
        self.bot = FakeBot(); m.bot = self.bot
        m.OWNER_ID = 1
        for p in (m.DB_FILE, m.SETTINGS_FILE):
            if p.exists(): p.unlink()
        m.cache_clear_all()
        with m._runner_lock: m.RUNNING.clear()
        m.USER_STATES.clear()
        coupon_path = getattr(m, "_coupon_ledger_path", None)
        if coupon_path:
            try:
                Path(coupon_path()).unlink()
            except FileNotFoundError:
                pass
        m._reload_plans()
        self.acks = []
        m.ack = lambda call, text="": self.acks.append(text)
        m.show_menu = lambda *a, **k: None
        m.show_text = lambda *a, **k: None
        m.render_main_menu = lambda *a, **k: None
        m.admin_only_call = lambda *a, **k: True
        m.loading = lambda *a, **k: None
        m.audit = lambda *a, **k: None
        m.notify_owner = lambda *a, **k: None
        m._resume_bots_async = lambda uid: m._resume_expiry_stopped_bots(uid)   # synchronous in tests
        self.m_start_child = m.start_child

    # helpers
    def add_user(self, uid, **kw):
        m = self.m
        d = m.db_load()
        u = {"_id": uid, "name": "U%d" % uid, "username": "", "plan": "free", "plan_expires": None, "wallet": 0,
             "stats": {"commands": 0, "bots_uploaded": 0, "logins": 1}, "joined": m.ts_iso()}
        u.update(kw); d["users"][str(uid)] = u; m.db_save(d); return u

    def user(self, uid): return self.m.db_load_ro()["users"][str(uid)]

    def set_user(self, uid, **kw):
        d = self.m.db_load(); d["users"][str(uid)].update(kw); self.m.db_save(d)

    def add_bot(self, uid, bid, running=False):
        m = self.m
        bdir = Path(self.tmp) / "bots" / bid; bdir.mkdir(parents=True, exist_ok=True)
        (bdir / "bot.py").write_text("print('hi')"); (bdir / "data.txt").write_text("keep me")
        doc = {"_id": bid, "owner": uid, "name": bid, "dir": str(bdir), "status": "running" if running else "stopped", "env": {}}
        m.save_bot(doc)
        if running:
            with m._runner_lock:
                m.RUNNING[bid] = {"proc": FakeProc(), "kind": "py", "started": 0, "log": [], "dir": str(bdir),
                                  "name": bid, "owner": uid, "manual_stop": False}
        return bdir

    def make_plan(self, key="p7", **kw):
        d = dict(name="Seven", days=7, max_bots=3, price=100, price_coins=100, ram=256); d.update(kw)
        self.m._plan_update(key, **d)

    def make_coupon(self, code="SAVE20", **kw):
        m = self.m
        d = m.db_load()
        c = {"discount_pct": 20, "plan": "any", "max_uses": 5, "uses_left": 5, "per_user_limit": 1, "enabled": True, "used_by": []}
        c.update(kw); d["coupons"][code] = c; m.db_save(d)


class PlanSystemTests(Base):
    def test_custom_days_plans_and_per_plan_limits(self):
        for key, days, bots in (("d2", 2, 1), ("d7", 7, 2), ("d15", 15, 4), ("d30", 30, 8), ("d45", 45, 9)):
            self.make_plan(key, name=key, days=days, max_bots=bots)
        for key, days, bots in (("d2", 2, 1), ("d7", 7, 2), ("d15", 15, 4), ("d30", 30, 8), ("d45", 45, 9)):
            self.assertEqual((self.m.PLAN_LIMITS[key]["days"], self.m.PLAN_LIMITS[key]["max_bots"]), (days, bots))
        self.add_user(10)
        self.m.grant_plan(10, "d15", notify=False)
        exp = self.m.pcore.parse_dt(self.user(10)["plan_expires"])
        self.assertAlmostEqual((exp - self.m.now_utc()).total_seconds(), 15 * 86400, delta=10)
        self.assertEqual(self.m.user_max_bots(self.user(10)), 4)

    def test_plan_edit_enable_disable_delete_persist(self):
        self.make_plan("p7")
        self.m._plan_update("p7", price=150, days=9, enabled=False)
        self.m.cache_clear_all(); self.m._reload_plans()                     # "restart"
        p = self.m.PLAN_LIMITS["p7"]
        self.assertEqual((p["price"], p["days"], p["enabled"]), (150, 9, False))
        self.assertNotIn("p7", [k for k, _ in self.m.user_visible_plans()])
        self.assertEqual(self.m._plan_delete("p7"), "Plan deleted.")
        self.assertNotIn("p7", self.m.PLAN_LIMITS)

    def test_delete_with_active_users_archives(self):
        self.make_plan("p7"); self.add_user(10); self.m.grant_plan(10, "p7", notify=False)
        self.assertIn("archived", self.m._plan_delete("p7"))
        self.assertTrue(self.m.PLAN_LIMITS["p7"]["deleted"])
        self.assertEqual(self.m.user_max_bots(self.user(10)), 3)              # subscriber keeps limits

    def test_legacy_settings_migrated(self):
        m = self.m
        m.set_setting("plan_price_pro", 555); m.set_setting("plan_max_bots_pro", 11)
        m._reload_plans()
        self.assertEqual((m.PLAN_LIMITS["pro"]["price"], m.PLAN_LIMITS["pro"]["max_bots"]), (555, 11))
        self.assertIsNone(m.get_setting("plan_price_pro"))

    def test_free_trial_feature_removed(self):
        self.assertNotIn("trial", self.m.PLAN_LIMITS)
        self.assertNotIn("trial", [k for k, _ in self.m.user_visible_plans()])
        self.assertFalse(hasattr(self.m, "action_trial_claim"))


class ExpiryTests(Base):
    def test_expiry_stops_all_bots_keeps_data_and_resumes_on_new_plan(self):
        m = self.m
        self.make_plan("p7", max_bots=2); self.add_user(30)
        m.grant_plan(30, "p7", notify=False)
        for b in ("a", "b", "c"): self.add_bot(30, b, running=(b != "c"))
        self.set_user(30, plan_expires=(m.now_utc() - timedelta(minutes=1)).isoformat())
        m._expire_due_plans()
        self.assertEqual({b["status"] for b in m.list_user_bots(30)}, {"stopped"})
        self.assertTrue(all(Path(b["dir"], "data.txt").exists() for b in m.list_user_bots(30)))
        self.assertTrue(any("expired" in t.lower() for t in self.bot.texts(30)))
        # with Free hosting turned off by admin (Free max bots = 0) an expired user cannot start a bot
        m._plan_update("free", max_bots=0)
        res = m.start_child(m.find_bot("a")); self.assertFalse(res["ok"]); self.assertIn("no active plan", res["error"].lower())
        # an expired-but-not-yet-downgraded record is also refused with the expiry message
        d = m.db_load(); d["users"]["30"]["plan"] = "p7"; d["users"]["30"]["plan_expires"] = (m.now_utc() - timedelta(minutes=1)).isoformat(); m.db_save(d)
        res = m.start_child(m.find_bot("a")); self.assertFalse(res["ok"]); self.assertIn("expired", res["error"].lower())
        d = m.db_load(); d["users"]["30"]["plan"] = "free"; d["users"]["30"]["plan_expires"] = None; m.db_save(d)
        m._plan_update("free", max_bots=2)
        # buy plan again -> flagged bots resume, limited by plan (2)
        started = []
        def fake_start(b):
            err = m._plan_gate_error(b)
            if err: return {"ok": False, "error": err}
            with m._runner_lock:
                m.RUNNING[b["_id"]] = {"proc": FakeProc(), "owner": b["owner"], "manual_stop": False}
            started.append(b["_id"]); return {"ok": True}
        m.start_child = fake_start
        m.grant_plan(30, "p7", notify=False)
        self.assertEqual(sorted(started), ["a", "b"])                           # limit 2 respected

    def test_expiry_engine_idempotent_and_free_users_untouched(self):
        m = self.m
        self.make_plan("p7"); self.add_user(31); self.add_user(32)
        m.grant_plan(31, "p7", notify=False)
        self.set_user(31, plan_expires=(m.now_utc() - timedelta(seconds=1)).isoformat())
        self.assertEqual(len(m._expire_due_plans()), 1)
        self.assertEqual(len(m._expire_due_plans()), 0)
        self.assertEqual(self.user(32)["plan"], "free")

    def test_expiry_survives_restart(self):
        m = self.m
        self.make_plan("p7"); self.add_user(33); m.grant_plan(33, "p7", notify=False)
        self.set_user(33, plan_expires=(m.now_utc() - timedelta(hours=3)).isoformat())    # expired while "down"
        m.cache_clear_all(); m._boot_migrate_and_load_plans()                              # boot
        m.downgrade_expired_users()                                                          # first cron tick
        self.assertEqual(self.user(33)["plan"], "free")

    def test_24h_reminder_once_with_name_and_date(self):
        m = self.m
        self.make_plan("p7", name="Seven Day"); self.add_user(40); self.add_user(41); self.add_user(42)
        m.grant_plan(40, "p7", notify=False); m.grant_plan(41, "p7", notify=False); m.grant_plan(42, "p7", notify=False)
        self.set_user(40, plan_expires=(m.now_utc() + timedelta(hours=23)).isoformat())
        self.set_user(41, plan_expires=(m.now_utc() + timedelta(hours=30)).isoformat())
        self.assertEqual(m._send_expiry_reminders(), 1)
        self.assertEqual(m._send_expiry_reminders(), 0)                                      # only once
        m.cache_clear_all(); self.assertEqual(m._send_expiry_reminders(), 0)               # also after restart
        txt = self.bot.texts(40)[0]
        self.assertIn("Seven Day", txt); self.assertIn("IST", txt)
        self.assertEqual(self.bot.texts(41), [])
        # 41 enters the window later -> gets exactly one
        self.set_user(41, plan_expires=(m.now_utc() + timedelta(hours=20)).isoformat())
        self.assertEqual(m._send_expiry_reminders(), 1)

    def test_legacy_expiry_paths_delegate(self):
        m = self.m
        self.make_plan("p7"); self.add_user(43); m.grant_plan(43, "p7", notify=False)
        self.add_bot(43, "z", running=True)
        self.set_user(43, plan_expires=(m.now_utc() - timedelta(seconds=1)).isoformat())
        self.assertEqual(m._sub_check_all_expiries()[0][0], 43)
        self.assertEqual(m.find_bot("z")["status"], "stopped")                                # old hourly path now stops bots too


class StartGateTests(Base):
    def test_limit_and_exempt_owner(self):
        m = self.m
        self.make_plan("p7", max_bots=1); self.add_user(50); m.grant_plan(50, "p7", notify=False)
        self.add_bot(50, "r1", running=True); self.add_bot(50, "r2")
        self.assertIn("limit", m._plan_gate_error(m.find_bot("r2")).lower())
        self.assertIsNone(m._plan_gate_error(m.find_bot("r1")))                              # the running one itself is fine
        self.add_user(1); self.add_bot(1, "own", running=False)
        self.assertIsNone(m._plan_gate_error(m.find_bot("own")))                              # owner exempt


class PurchaseTests(Base):
    def buy(self, uid, plan):
        self.acks.clear(); self.m.action_coin_buy_confirm(call_for(uid), plan)

    def test_coin_purchase_with_coupon_exact_example(self):
        m = self.m
        self.make_plan("p7", price=100, price_coins=100); self.add_user(60, wallet=150)
        self.make_coupon("SAVE20", discount_pct=20); self.set_user(60, pending_coupon="SAVE20")
        self.buy(60, "p7")
        u = self.user(60)
        self.assertEqual(u["wallet"], 70)                                                     # 150 - 80
        self.assertEqual(u["plan"], "p7")
        self.assertAlmostEqual((m.pcore.parse_dt(u["plan_expires"]) - m.now_utc()).total_seconds(), 7 * 86400, delta=10)
        self.assertEqual(m.db_load_ro()["coupons"]["SAVE20"]["uses_left"], 4)
        self.assertNotIn("pending_coupon", u)
        h = u["coin_history"][-1]
        self.assertEqual((h["type"], h["kind"], h["amount"], h["balance"]), ("debit", "purchase", 80, 70))
        self.assertEqual(u["transactions"][-1]["type"], "plan_purchase_coins")
        # coupon cannot be applied a second time by the same user (per-user limit 1)
        self.set_user(60, pending_coupon="SAVE20", wallet=500)
        self.buy(60, "p7")
        self.assertEqual(self.user(60)["wallet"], 400)                                        # full price 100, no discount
        self.assertEqual(m.db_load_ro()["coupons"]["SAVE20"]["uses_left"], 4)

    def test_fixed_coupon_scales_to_coins(self):
        self.make_plan("p7", price=100, price_coins=200); self.add_user(61, wallet=500)
        self.make_coupon("FLAT25", discount_pct=0, discount_flat=25); self.set_user(61, pending_coupon="FLAT25")
        self.buy(61, "p7")
        self.assertEqual(self.user(61)["wallet"], 500 - 150)                                  # 25% of price -> 25% of 200

    def test_insufficient_coins_changes_nothing_and_does_not_burn_coupon(self):
        m = self.m
        self.make_plan("p7"); self.add_user(62, wallet=50); self.make_coupon("SAVE20"); self.set_user(62, pending_coupon="SAVE20")
        self.buy(62, "p7")
        u = self.user(62)
        self.assertEqual((u["wallet"], u["plan"]), (50, "free"))
        self.assertEqual(m.db_load_ro()["coupons"]["SAVE20"]["uses_left"], 5)
        self.assertEqual(u.get("coin_history", []), [])

    def test_bad_coupons_give_errors_not_discount(self):
        m = self.m
        self.make_plan("p7"); self.add_user(63, wallet=500)
        past = (m.now_utc() - timedelta(days=1)).isoformat()
        self.make_coupon("OLD", expiry=past); self.make_coupon("OFF", enabled=False)
        self.make_coupon("USED", uses_left=0); self.make_coupon("WRONG", plan="pro")
        for code, word in (("OLD", "expired"), ("OFF", "disabled"), ("USED", "limit"), ("WRONG", "plan"), ("NOPE", "invalid")):
            ok, err, _ = m._coupon_validate(code, 63, "p7")
            self.assertFalse(ok, code); self.assertIn(word, err.lower(), code)
        self.set_user(63, pending_coupon="OLD")
        self.buy(63, "p7")
        self.assertEqual(self.user(63)["wallet"], 400)                                        # charged full price; invalid coupon ignored

    def test_total_usage_limit(self):
        m = self.m
        self.make_plan("p7"); self.make_coupon("ONE", max_uses=1, uses_left=1)
        for uid in (64, 65):
            self.add_user(uid, wallet=500); self.set_user(uid, pending_coupon="ONE"); self.buy(uid, "p7")
        self.assertEqual(self.user(64)["wallet"], 420); self.assertEqual(self.user(65)["wallet"], 400)

    def test_disabled_or_unknown_plan_cannot_be_bought_and_no_free_paid_plan(self):
        m = self.m
        self.make_plan("p7", enabled=False); self.add_user(66, wallet=500)
        self.buy(66, "p7"); self.assertEqual((self.user(66)["plan"], self.user(66)["wallet"]), ("free", 500))
        for plan in ("trial", "free", "nonexistent"):
            self.buy(66, plan); self.assertEqual(self.user(66)["plan"], "free")
        self.add_user(67, wallet=0); self.make_plan("p8"); self.buy(67, "p8")
        self.assertEqual(self.user(67)["plan"], "free")

    def test_same_plan_extends_different_replaces(self):
        m = self.m
        self.make_plan("p7"); self.make_plan("p30", name="Thirty", days=30, price=300, price_coins=300)
        self.add_user(68, wallet=1000)
        self.buy(68, "p7"); self.buy(68, "p7")
        self.assertAlmostEqual((m.pcore.parse_dt(self.user(68)["plan_expires"]) - m.now_utc()).total_seconds(), 14 * 86400, delta=10)
        self.buy(68, "p30")
        self.assertEqual(self.user(68)["plan"], "p30")
        self.assertAlmostEqual((m.pcore.parse_dt(self.user(68)["plan_expires"]) - m.now_utc()).total_seconds(), 30 * 86400, delta=10)
        self.assertEqual(self.user(68)["wallet"], 1000 - 100 - 100 - 300)

    def test_grant_plan_idempotent(self):
        m = self.m
        self.make_plan("p7"); self.add_user(69)
        m.grant_plan(69, "p7", notify=False, activation_id="X1")
        e1 = self.user(69)["plan_expires"]
        m.grant_plan(69, "p7", notify=False, activation_id="X1")
        self.assertEqual(self.user(69)["plan_expires"], e1)

    def test_upi_proof_flow_guard_and_approval_uses_plan_days(self):
        m = self.m
        self.make_plan("p7"); self.add_user(70)
        pay = {"id": "PAY1", "uid": 70, "plan": "p7", "amount": 100, "status": "pending", "method": "upi",
               "duration_days": 7, "ts": m.ts_iso()}
        d = m.db_load(); d["payments"].append(pay); m.db_save(d)
        m._action_payment_approve_locked(call_for(1), "PAY1"); m._action_payment_approve_locked(call_for(1), "PAY1")
        u = self.user(70)
        self.assertEqual(u["plan"], "p7")
        self.assertAlmostEqual((m.pcore.parse_dt(u["plan_expires"]) - m.now_utc()).total_seconds(), 7 * 86400, delta=10)   # not 14: no double

    def test_legacy_payment_request_approval_uses_plan_days_once(self):
        m = self.m
        self.make_plan("p7"); self.add_user(71)
        req = m._payment_create_request(71, "p7", 100, "upi")
        self.assertTrue(m._payment_approve(req["id"], 1)[0]); self.assertFalse(m._payment_approve(req["id"], 1)[0])
        self.assertAlmostEqual((m.pcore.parse_dt(self.user(71)["plan_expires"]) - m.now_utc()).total_seconds(), 7 * 86400, delta=10)   # was hard-coded 30


class TopUpTests(Base):
    def make_topup(self, uid, pid, amount=100, **kw):
        d = self.m.db_load()
        p = {"id": pid, "uid": uid, "amount": amount, "status": "pending", "kind": "wallet_topup", "method": "upi", "ts": self.m.ts_iso(),
             "utr": pid + "UTR", "coins": round(amount * self.m.coins_per_inr(), 2)}
        p.update(kw); d["payments"].append(p); self.m.db_save(d)

    def test_approve_credits_once(self):
        m = self.m
        self.add_user(80); self.make_topup(80, "T1", 100)
        m._action_payment_approve_locked(call_for(1), "T1")
        m._action_payment_approve_locked(call_for(1), "T1")                                   # double click
        u = self.user(80)
        self.assertEqual(u["wallet"], 100)
        self.assertEqual(len([h for h in u["coin_history"] if h["kind"] == "topup"]), 1)
        self.assertTrue(any("100" in t and "Coins" in t for t in self.bot.texts(80)))

    def test_status_reset_still_cannot_double_credit(self):
        m = self.m
        self.add_user(81); self.make_topup(81, "T2", 50)
        m._action_payment_approve_locked(call_for(1), "T2")
        d = m.db_load(); next(p for p in d["payments"] if p["id"] == "T2")["status"] = "pending"; m.db_save(d)   # corrupted/replayed state
        m._action_payment_approve_locked(call_for(1), "T2")
        self.assertEqual(self.user(81)["wallet"], 50)

    def test_reject_gives_nothing_and_cannot_be_approved_after(self):
        m = self.m
        self.add_user(82); self.make_topup(82, "T3", 70)
        m.action_payment_reject(call_for(1), "T3"); m._action_payment_approve_locked(call_for(1), "T3")
        self.assertEqual(self.user(82)["wallet"], 0)

    def test_rate_applied(self):
        m = self.m
        m.set_setting("coins_per_inr", 2)
        self.add_user(83); self.make_topup(83, "T4", 100)
        m._action_payment_approve_locked(call_for(1), "T4")
        self.assertEqual(self.user(83)["wallet"], 200)

    def test_legacy_topup_without_coins_field_uses_rate(self):
        m = self.m
        self.add_user(84); self.make_topup(84, "T5", 40); d = m.db_load(); next(p for p in d["payments"] if p["id"] == "T5").pop("coins"); m.db_save(d)
        m._action_payment_approve_locked(call_for(1), "T5")
        self.assertEqual(self.user(84)["wallet"], 40)

    def test_topped_up_coins_buy_plan(self):
        m = self.m
        self.make_plan("p7"); self.add_user(85); self.make_topup(85, "T6", 100)
        m._action_payment_approve_locked(call_for(1), "T6"); m.action_coin_buy_confirm(call_for(85), "p7")
        self.assertEqual((self.user(85)["plan"], self.user(85)["wallet"]), ("p7", 0))


class ReferralTests(Base):
    def new_user(self, uid, ref=None):
        tu = _t.SimpleNamespace(id=uid, first_name="N%d" % uid, username="n%d" % uid)
        return self.m.get_or_create_user(tu, ref=ref)

    def test_referral_flow(self):
        m = self.m
        self.add_user(90)
        m.set_setting("referral_reward_amount", 25)
        _, is_new = self.new_user(91, ref=90)
        self.assertTrue(is_new)
        # A referral is pending until the new user passes verification.
        r = self.user(90)
        self.assertEqual(r["wallet"], 0)
        self.assertEqual(r.get("referrals", []), [])
        m._mark_verified(91)
        r = self.user(90)
        self.assertEqual((r["wallet"], r["ref_count"], r["referral_earnings"], r.get("bot_slots_bonus", 0)), (25, 1, 25, 0))
        self.assertEqual(r["referrals"][0]["uid"], 91)
        self.new_user(91, ref=90); self.new_user(91, ref=92)                                   # existing user clicking links again
        self.assertFalse(m._ref_process(91, 90))
        self.assertEqual(self.user(90)["wallet"], 25)
        self.assertTrue(any("25" in t and "Credits" in t for t in self.bot.texts(90)))
        self.assertEqual(m._lb_top_by_referrals(5)[0][2], 1)                                   # leaderboard sees it
        # referral coins buy a plan
        self.make_plan("p7", price=20, price_coins=20)
        m.action_coin_buy_confirm(call_for(90), "p7")
        self.assertEqual((self.user(90)["plan"], self.user(90)["wallet"]), ("p7", 5))
        # statement shows referral coins
        self.assertIn("Referral", m.coin_history_text(self.user(90)))

    def test_referral_toggle_off_and_self_ref(self):
        m = self.m
        self.add_user(93); m.set_setting("referral_enabled", False)
        self.new_user(94, ref=93); m._mark_verified(94); self.assertEqual(self.user(93)["wallet"], 0)
        m.set_setting("referral_enabled", True)
        self.new_user(93, ref=93)                                                              # existing user, ignored
        self.new_user(95, ref=95); self.assertNotIn("95", [str(r["uid"]) for r in self.user(93).get("referrals", [])])

    def test_unverified_and_invalid_referrals_do_not_reward(self):
        m = self.m
        self.add_user(96)
        self.new_user(97, ref=96)
        self.assertFalse(m._ref_process(97, 96))
        self.assertFalse(m._ref_process(999, 96))
        self.assertEqual(self.user(96)["wallet"], 0)
        m._mark_verified(97)
        self.assertEqual(self.user(96)["wallet"], 20)


class BackupTests(Base):
    def test_complete_backup_is_valid_and_contains_database_without_saved_github_token(self):
        import zipfile
        m = self.m
        self.add_user(111, wallet=42, coin_history=[{"kind": "test", "amount": 42}])
        m.set_setting("github_token", "NEVER-IN-BACKUP")
        target = m._make_complete_backup_zip()
        try:
            with zipfile.ZipFile(target) as archive:
                self.assertIsNone(archive.testzip())
                names = archive.namelist()
                self.assertIn("backup_manifest.json", names)
                self.assertIn("storage/data/panel_db.json", names)
                saved_db = json.loads(archive.read("storage/data/panel_db.json"))
                self.assertEqual(saved_db["users"]["111"]["wallet"], 42)
                settings_names = [n for n in names if n.endswith("panel_settings.json")]
                if settings_names:
                    self.assertNotIn("NEVER-IN-BACKUP", archive.read(settings_names[0]).decode())
        finally:
            target.unlink(missing_ok=True)

    def test_restore_refuses_archive_older_than_local_database(self):
        import base64
        import io
        import tarfile
        m = self.m
        self.add_user(112, wallet=77)
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            payload = json.dumps({"users": {"112": {"wallet": 1}}}).encode()
            info = tarfile.TarInfo("storage/data/panel_db.json")
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
            manifest = json.dumps({"created_at_utc": "2000-01-01T00:00:00+00:00"}).encode()
            info = tarfile.TarInfo("backup_manifest.json")
            info.size = len(manifest)
            archive.addfile(info, io.BytesIO(manifest))
        body = base64.b64encode(buffer.getvalue()).decode()
        response = _t.SimpleNamespace(status_code=200, json=lambda: {"content": body})
        m.GH.update({"token": "test", "repo": "owner/repo", "branch": "main"})
        with mock.patch.object(m, "_gh", return_value=response):
            result = m.gh_restore_now(overwrite=True)
        self.assertFalse(result["ok"])
        self.assertIn("newer local database", result["error"])
        self.assertEqual(self.user(112)["wallet"], 77)

    def test_owner_zip_github_upload_uses_snapshot_before_latest(self):
        m = self.m
        target = Path(self.tmp) / "owner-test.zip"
        target.write_bytes(b"sample-complete-zip")
        m.GH.update({"token": "test", "repo": "owner/repo", "branch": "main"})
        uploaded = []
        with mock.patch.object(m, "_gh_ensure_branch", return_value=True), \
             mock.patch.object(m, "_gh_put_file", side_effect=lambda path, data, msg: uploaded.append((path, data)) or True):
            result = m._gh_upload_owner_backup_zip(target)
        self.assertTrue(result["ok"])
        self.assertEqual(uploaded[0][1], b"sample-complete-zip")
        self.assertTrue(uploaded[0][0].startswith("backups/owner-"))
        self.assertEqual(uploaded[1][0], "backups/owner-latest.zip")

    def test_github_branch_creation_failure_reports_permission_issue(self):
        m = self.m
        m.GH.update({"token": "secret-value", "repo": "owner/repo", "branch": "backup"})
        responses = [
            _t.SimpleNamespace(status_code=404, json=lambda: {}, headers={}),
            _t.SimpleNamespace(status_code=200, json=lambda: {"default_branch": "main"}, headers={}),
            _t.SimpleNamespace(status_code=200, json=lambda: {"object": {"sha": "abc"}}, headers={}),
            _t.SimpleNamespace(status_code=403, json=lambda: {"message": "Resource not accessible by personal access token"}, headers={}),
        ]
        with mock.patch.object(m, "_gh", side_effect=responses):
            self.assertFalse(m._gh_ensure_branch())
        self.assertIn("HTTP 403", m.GH["lastError"])
        self.assertIn("Contents: Read and write", m.GH["lastError"])
        self.assertNotIn("secret-value", m.GH["lastError"])

    def test_failed_snapshot_does_not_replace_latest_and_returns_api_error(self):
        m = self.m
        m.GH.update({"token": "test", "repo": "owner/repo", "branch": "main", "inProgress": False})
        archive = Path(self.tmp) / "sample.tar.gz"
        archive.write_bytes(b"backup-data")
        attempted = []
        def fail_upload(path, _payload, _message):
            attempted.append(path)
            m.GH["lastError"] = f"Write {path}: HTTP 403: Resource not accessible by personal access token"
            return False
        with mock.patch.object(m, "_gh_ensure_branch", return_value=True), \
             mock.patch.object(m, "_make_tarball", return_value=archive), \
             mock.patch.object(m, "_gh_put_file", side_effect=fail_upload):
            result = m.gh_backup_now()
        self.assertFalse(result["ok"])
        self.assertIn("Snapshot upload failed", result["error"])
        self.assertIn("HTTP 403", result["error"])
        self.assertEqual(len(attempted), 1)
        self.assertTrue(attempted[0].startswith("backups/"))


class PollingGuardTests(Base):
    def test_detects_duplicate_getupdates_conflict(self):
        conflict = RuntimeError("409 Conflict: terminated by other getUpdates request")
        ordinary = RuntimeError("temporary network timeout")
        self.assertTrue(self.m._is_telegram_polling_conflict(conflict))
        self.assertFalse(self.m._is_telegram_polling_conflict(ordinary))

    def test_detects_telegram_exception_error_code_409(self):
        conflict = RuntimeError("poll failed")
        conflict.error_code = 409
        self.assertTrue(self.m._is_telegram_polling_conflict(conflict))


class AdminTests(Base):
    def test_admin_wallet_view_and_adjust(self):
        m = self.m
        self.add_user(100, wallet=10)
        msg = _t.SimpleNamespace(chat=_t.SimpleNamespace(id=1), from_user=_t.SimpleNamespace(id=1), text="")
        m._handle_wallet_adjust(msg, 1, "100 +15"); self.assertEqual(self.user(100)["wallet"], 25)
        m._handle_wallet_adjust(msg, 1, "100 -100"); self.assertEqual(self.user(100)["wallet"], 0)        # floors at 0
        m._handle_wallet_adjust(msg, 1, "100 =40"); self.assertEqual(self.user(100)["wallet"], 40)
        m._handle_wallet_adjust(msg, 1, "view 100")
        self.assertIn("admin_adjust", json.dumps(self.user(100)["coin_history"]))
        self.assertTrue(any("Admin" in t or "Coins" in t for t in self.bot.texts(1)))

    def test_plan_editor_text_flow(self):
        m = self.m
        msg = lambda t: _t.SimpleNamespace(chat=_t.SimpleNamespace(id=1), from_user=_t.SimpleNamespace(id=1), text=t)
        m.USER_STATES[1] = {"flow": "await_adm_plan_new", "step": 0, "data": {}}
        for t in ("Weekend", "45", "2", "1"):
            m._handle_adm_pcfg_text(msg(t), m.USER_STATES.get(1, {"flow": "await_adm_plan_new", "step": 3, "data": m.USER_STATES.get(1, {}).get("data", {})}))
        keys = [k for k, v in m.PLAN_LIMITS.items() if v["name"] == "Weekend"]
        self.assertEqual(len(keys), 1)
        p = m.PLAN_LIMITS[keys[0]]
        self.assertEqual((p["price_coins"], p["days"], p["max_bots"]), (45, 2, 1))
        m.USER_STATES[1] = {"flow": "await_adm_plan_field", "key": keys[0], "field": "days"}
        m._handle_adm_pcfg_text(msg("abc"), m.USER_STATES[1]); self.assertEqual(m.PLAN_LIMITS[keys[0]]["days"], 2)   # rejected
        m._handle_adm_pcfg_text(msg("15"), m.USER_STATES[1]); self.assertEqual(m.PLAN_LIMITS[keys[0]]["days"], 15)
        m.USER_STATES[1] = {"flow": "await_adm_cfg", "target": "trial_days"}; m._handle_adm_pcfg_text(msg("3"), m.USER_STATES[1])
        self.assertEqual(m.PLAN_LIMITS["trial"]["days"], 3)

    def test_legacy_plus_minus_buttons_still_work(self):
        m = self.m
        before = m.PLAN_LIMITS["pro"]["max_bots"]
        c = call_for(1); c.data = "adm_set_plan_inc_pro"
        m.render_adm_plans = lambda call: None
        m.render_admin_subroute(c, "adm_set_plan_inc_pro")
        self.assertEqual(m.PLAN_LIMITS["pro"]["max_bots"], before + 1)

    def test_migration_keeps_old_data(self):
        m = self.m
        d = m.db_load()
        d["users"]["200"] = {"_id": 200, "wallet": "75", "plan": "pro", "plan_expires": "2030-01-01T00:00:00Z", "referrals": [201], "ref_count": 1}
        d["users"]["201"] = {"_id": 201, "wallet": 0, "ref_by": 200}
        d["bots"]["bx"] = {"_id": "bx", "owner": 200}; d.pop("_schema_version", None); m.db_save(d)
        m._boot_migrate_and_load_plans()
        d2 = m.db_load_ro()
        self.assertEqual(d2["users"]["200"]["wallet"], 75); self.assertEqual(d2["users"]["200"]["plan"], "pro")
        self.assertIn("bx", d2["bots"])
        self.assertTrue(Path(str(m.DB_FILE) + ".pre_v2_backup").exists())


class ButtonRoutingTests(Base):
    """Every new button's callback must reach a handler (no dead buttons)."""
    def test_all_new_callbacks_are_handled(self):
        m = self.m
        self.make_plan("p7"); self.add_user(1, wallet=500); self.add_user(300, wallet=500)
        hits = []
        for name in ("render_coin_checkout", "start_coin_coupon", "action_coin_coupon_remove", "action_coin_buy_confirm",
                     "render_wallet_history", "render_wallet_payments", "_adm_pcfg_route"):
            orig = getattr(m, name)
            setattr(m, name, (lambda n, o: (lambda *a, **k: hits.append(n)))(name, orig))
        for data in ("coinbuy_p7", "coinbuyok_p7", "coinbuycp_p7", "coinbuyrm_p7", "wallet_hist", "wallet_payhist"):
            m._route_callback(call_for(300), data)
        for data in ("adm_pcfg_list", "adm_pcfg_view_p7", "adm_pcfg_set_pr_p7", "adm_pcfg_tog_p7", "adm_pcfg_del_p7",
                     "adm_pcfg_add", "adm_pcfg_trial", "adm_pcfg_trialtog", "adm_pcfg_tset_days", "adm_pcfg_rate"):
            m.render_admin_subroute(call_for(1), data)
        self.assertEqual(len(hits), 6 + 10, hits)
        self.assertNotIn("?", self.acks)

    def test_real_screens_render_without_errors(self):
        m = self.m
        self.make_plan("p7"); self.add_user(1); self.add_user(301, wallet=500, coin_history=[])
        m.show_text = lambda *a, **k: self.acks.append("rendered")
        m.show_menu = lambda *a, **k: self.acks.append("rendered")
        c = call_for(301)
        for fn in (m.render_plans_menu, m.render_wallet, m.render_wallet_history, m.render_wallet_payments,
                   m.render_referral, m.render_trial, m.render_profile):
            fn(c)
        m.render_plan_detail(c, "p7"); m.render_payment_methods_for(c, "p7"); m.render_coin_checkout(c, "p7")
        a = call_for(1)
        for fn in (m._render_pcfg_list, m._render_pcfg_trial, m.render_adm_plans, m.render_adm_sub_expiring, m.render_adm_sub_expired,
                   m.render_adm_payments, m.render_adm_referral_sys, m.render_adm_lb_referrals):
            fn(a)
        m._render_pcfg_view(a, "p7")
        self.assertGreaterEqual(self.acks.count("rendered"), 15)


if __name__ == "__main__":
    unittest.main()


class DatabasePersistenceTests(Base):
    def test_merge_preserves_old_records_and_adds_new_users_without_duplicate_ids(self):
        old = {"users": {str(i): {"wallet": i, "plan": "pro"} for i in range(1, 151)},
               "payments": [{"id": "p1"}], "bots": {"bot-a": {"owner": 1}}}
        current = {"users": {str(i): {"wallet": 700 + i, "local_note": "keep"} for i in range(140, 161)},
                   "payments": [{"id": "p1"}, {"id": "p2"}], "bots": {}}
        merged = self.m.merge_database(old, current)
        self.assertEqual(len(merged["users"]), 160)
        self.assertEqual(merged["users"]["1"]["wallet"], 1)
        self.assertEqual(merged["users"]["150"]["local_note"], "keep")
        self.assertEqual(merged["payments"], [{"id": "p1"}, {"id": "p2"}])
        self.assertEqual(merged["bots"]["bot-a"]["owner"], 1)

    def test_invalid_import_does_not_overwrite_database(self):
        d = self.m.db_load(); d["users"]["42"] = {"wallet": 91}; self.m.db_save(d)
        before = self.m.DB_FILE.read_bytes()
        with self.assertRaises((ValueError, UnicodeDecodeError)):
            self.m.import_database_json(b'{"users": ["bad"]}')
        self.assertEqual(self.m.DB_FILE.read_bytes(), before)

    def test_import_saves_validated_database_and_atomic_write(self):
        payload = json.dumps({"users": {str(i): {"wallet": i} for i in range(1, 121)}, "bots": {}, "payments": []}).encode()
        result = self.m.import_database_json(payload)
        self.assertEqual(len(result["users"]), 120)
        self.assertEqual(len(json.loads(self.m.DB_FILE.read_text())["users"]), 120)
        self.assertFalse(self.m.DB_FILE.with_suffix(self.m.DB_FILE.suffix + ".tmp").exists())

    def test_missing_startup_janitor_target_is_defined(self):
        self.assertTrue(callable(self.m._verify_state_janitor))

    def test_callback_is_acknowledged_before_database_work(self):
        m = self.m
        call = call_for(777)
        call.data = "menu_main"
        answered = []
        m.ack = lambda c, text="": answered.append((c.id, text))
        with mock.patch.object(m, "_is_duplicate_callback", return_value=False), \
             mock.patch.object(m.RATE, "allow", return_value=True), \
             mock.patch.object(m, "banned_block", return_value=False), \
             mock.patch.object(m, "get_or_create_user", side_effect=RuntimeError("db unavailable")), \
             mock.patch.object(m.bot, "send_message"):
            m.cb_root(call)
        self.assertEqual(answered, [(call.id, "")])

    def test_legacy_user_without_stats_can_use_menu_callback(self):
        m = self.m
        d = m.db_load()
        d["users"]["777"] = {"_id": 777, "name": "Legacy", "wallet": 9,
                               "plan": "free", "verified": True}
        m.db_save(d)
        call = call_for(777); call.data = "menu_main"
        dispatched = []
        with mock.patch.object(m, "_is_duplicate_callback", return_value=False), \
             mock.patch.object(m.RATE, "allow", return_value=True), \
             mock.patch.object(m, "banned_block", return_value=False), \
             mock.patch.object(m, "render_main_menu", side_effect=lambda *a, **k: dispatched.append(True)):
            m.cb_root(call)
        self.assertEqual(dispatched, [True])
        self.assertEqual(m.db_load_ro()["users"]["777"]["stats"]["logins"], 1)

    def test_unverified_callback_rechecks_disabled_channel_gate(self):
        m = self.m
        d = m.db_load(); d["users"]["778"] = {"_id": 778, "verified": False}; m.db_save(d)
        m.set_setting("channel_verify_enabled", False)
        call = call_for(778); call.data = "menu_main"
        dispatched = []
        with mock.patch.object(m, "_is_duplicate_callback", return_value=False), \
             mock.patch.object(m.RATE, "allow", return_value=True), \
             mock.patch.object(m, "banned_block", return_value=False), \
             mock.patch.object(m, "render_main_menu", side_effect=lambda *a, **k: dispatched.append(True)):
            m.cb_root(call)
        self.assertEqual(dispatched, [True])

    def test_github_backup_writes_database_version_and_latest(self):
        m = self.m
        d = m.db_load(); d["users"]["101"] = {"wallet": 5}; m.db_save(d)
        m.GH.update(token="fake", repo="owner/private", branch="main", autoEnabled=True)
        uploaded = []
        with mock.patch.object(m, "_gh_ensure_branch", return_value=True), \
             mock.patch.object(m, "_gh_put_file", side_effect=lambda path, content, message: uploaded.append((path, content)) or True):
            result = m.gh_backup_now()
        self.assertTrue(result["ok"], result)
        db_paths = [path for path, _ in uploaded if path.startswith("github-backups/database/")]
        self.assertEqual(len(db_paths), 2)
        self.assertIn("github-backups/database/latest/database.json", db_paths)
        version_payload = next(content for path, content in uploaded if "/versions/" in path)
        self.assertEqual(json.loads(version_payload)["users"]["101"]["wallet"], 5)
