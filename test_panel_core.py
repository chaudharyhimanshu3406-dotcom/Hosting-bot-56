"""Unit tests for panel_core.py (pure logic: coins, plans, trial, expiry, reminder, referral, migration)."""
import copy
import unittest
from datetime import datetime, timedelta, timezone

import panel_core as pc

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)


def db(**users):
    return {"users": {k: dict(v) for k, v in users.items()}, "payments": []}


def user(**kw):
    base = {"plan": "free", "plan_expires": None, "wallet": 0}
    base.update(kw)
    return base


class TimeTests(unittest.TestCase):
    def test_parse_variants(self):
        self.assertEqual(pc.parse_dt("2026-12-01T10:00:00Z"), NOW)
        self.assertEqual(pc.parse_dt("2026-12-01T10:00:00"), NOW)            # naive -> UTC
        self.assertEqual(pc.parse_dt("2026-12-01T15:30:00+05:30"), NOW)       # offset aware
        self.assertIsNone(pc.parse_dt("garbage"))
        self.assertIsNone(pc.parse_dt(None))

    def test_ist_display(self):
        self.assertIn("03:30 PM IST", pc.fmt_local(NOW))
        self.assertEqual(pc.fmt_local(None), "—")


class CoinTests(unittest.TestCase):
    def test_credit_debit_history(self):
        d = db(a=user())
        self.assertEqual(pc.coin_credit(d, "a", 100, "topup", "p1", now=NOW)[:2], (True, "ok"))
        self.assertEqual(pc.coin_debit(d, "a", 30, "purchase", "x1", now=NOW)[:2], (True, "ok"))
        self.assertEqual(d["users"]["a"]["wallet"], 70)
        self.assertEqual(len(d["users"]["a"]["coin_history"]), 2)
        self.assertEqual(d["users"]["a"]["coin_history"][-1]["balance"], 70)

    def test_no_double_credit_or_debit_same_ref(self):
        d = db(a=user())
        pc.coin_credit(d, "a", 50, "topup", "p1")
        self.assertEqual(pc.coin_credit(d, "a", 50, "topup", "p1")[1], "duplicate")
        pc.coin_debit(d, "a", 10, "purchase", "x1")
        self.assertEqual(pc.coin_debit(d, "a", 10, "purchase", "x1")[1], "duplicate")
        self.assertEqual(d["users"]["a"]["wallet"], 40)

    def test_never_negative(self):
        d = db(a=user(wallet=10))
        ok, code, bal = pc.coin_debit(d, "a", 10.01, "purchase", "x")
        self.assertFalse(ok); self.assertEqual(code, "insufficient"); self.assertEqual(d["users"]["a"]["wallet"], 10)
        self.assertEqual(pc.coin_admin_adjust(d, "a", "-", 999, 1)[3], 0.0)

    def test_invalid_amounts(self):
        d = db(a=user())
        for bad in (0, -5, "abc", float("nan"), float("inf")):
            self.assertFalse(pc.coin_credit(d, "a", bad, "topup", None)[0], bad)
        self.assertEqual(pc.coin_credit(d, "zz", 5, "topup")[1], "no_user")

    def test_admin_adjust_modes(self):
        d = db(a=user(wallet=20))
        self.assertEqual(pc.coin_admin_adjust(d, "a", "+", 5, 1)[3], 25)
        self.assertEqual(pc.coin_admin_adjust(d, "a", "=", 7.5, 1)[3], 7.5)
        self.assertFalse(pc.coin_admin_adjust(d, "a", "+", "x", 1)[0])
        self.assertEqual(d["users"]["a"]["coin_history"][-1]["kind"], "admin_adjust")

    def test_coupon_discount_in_coins(self):
        # Plan Rs100, 20% coupon -> Rs80 -> 100 coins become 80 coins
        self.assertEqual(pc.coin_price_after_discount(100, 100, 80), 80)
        # coin price differs from rupee price: same proportion
        self.assertEqual(pc.coin_price_after_discount(100, 150, 80), 120)
        self.assertEqual(pc.coin_price_after_discount(100, 100, 0), 0)      # 100% coupon
        self.assertEqual(pc.coin_price_after_discount(0, 50, 0), 50)

    def test_history_cap(self):
        d = db(a=user())
        for i in range(pc.COIN_HISTORY_CAP + 25):
            pc.coin_credit(d, "a", 1, "referral", f"r{i}")
        self.assertEqual(len(d["users"]["a"]["coin_history"]), pc.COIN_HISTORY_CAP)


class PlanTests(unittest.TestCase):
    def test_normalize_and_custom_days(self):
        for days in (2, 7, 15, 30, 45):
            p = pc.normalize_plan("p%d" % days, {"name": "P", "days": days, "max_bots": 3, "price": 49})
            self.assertEqual(p["days"], days)
            self.assertEqual(p["price_coins"], 49)           # follows price until set
        self.assertEqual(pc.normalize_plan("x1", {"days": 0})["days"], 1)

    def test_parse_fields(self):
        self.assertEqual(pc.parse_plan_field("days", "7"), (True, 7))
        self.assertFalse(pc.parse_plan_field("days", "0")[0])
        self.assertFalse(pc.parse_plan_field("price", "-1")[0])
        self.assertTrue(pc.parse_plan_field("price", "99.5")[0])
        self.assertTrue(pc.parse_plan_field("sale_until", "2027-01-31")[0])
        self.assertFalse(pc.parse_plan_field("sale_until", "31/01/2027")[0])

    def test_on_sale(self):
        self.assertTrue(pc.plan_on_sale({"enabled": True}, NOW)[0])
        self.assertFalse(pc.plan_on_sale({"enabled": False}, NOW)[0])
        self.assertFalse(pc.plan_on_sale({"hidden": True}, NOW)[0])
        self.assertFalse(pc.plan_on_sale({"sale_until": (NOW - timedelta(days=1)).isoformat()}, NOW)[0])
        self.assertTrue(pc.plan_on_sale({"sale_until": (NOW + timedelta(days=1)).isoformat()}, NOW)[0])

    def test_keys(self):
        self.assertTrue(pc.valid_plan_key("p7"))
        for bad in ("free", "trial", "a_b", "A", "x", "waytoolongplankey"):
            self.assertFalse(pc.valid_plan_key(bad), bad)


class ActivationTests(unittest.TestCase):
    def test_fresh_days(self):
        u = user()
        info = pc.activate_plan(u, "p7", 7, NOW)
        self.assertEqual(info["mode"], "fresh")
        self.assertEqual(pc.parse_dt(u["plan_expires"]), NOW + timedelta(days=7))

    def test_same_plan_extends(self):
        u = user()
        pc.activate_plan(u, "p7", 7, NOW)
        info = pc.activate_plan(u, "p7", 7, NOW + timedelta(days=2))
        self.assertEqual(info["mode"], "extended")
        self.assertEqual(pc.parse_dt(u["plan_expires"]), NOW + timedelta(days=14))

    def test_different_plan_replaces(self):
        u = user()
        pc.activate_plan(u, "p7", 7, NOW)
        info = pc.activate_plan(u, "p30", 30, NOW + timedelta(days=2))
        self.assertEqual(info["mode"], "replaced"); self.assertEqual(info["previous_plan"], "p7")
        self.assertEqual(pc.parse_dt(u["plan_expires"]), NOW + timedelta(days=32))

    def test_expired_then_buy_starts_now(self):
        u = user()
        pc.activate_plan(u, "p7", 7, NOW)
        info = pc.activate_plan(u, "p7", 7, NOW + timedelta(days=20))
        self.assertEqual(info["mode"], "fresh")
        self.assertEqual(pc.parse_dt(u["plan_expires"]), NOW + timedelta(days=27))

    def test_lifetime_not_shortened(self):
        u = user()
        pc.activate_plan(u, "life", 0, NOW, lifetime=True)
        self.assertEqual(pc.activate_plan(u, "life", 30, NOW)["mode"], "already_lifetime")
        self.assertTrue(u["plan_lifetime"]); self.assertIsNone(u["plan_expires"])
        self.assertIsNotNone(pc.purchase_blocker(u, "life", NOW))

    def test_activation_resets_reminder_marker(self):
        u = user(expiry_reminded_for="old")
        pc.activate_plan(u, "p7", 7, NOW)
        self.assertIsNone(u["expiry_reminded_for"])


class ExpiryTests(unittest.TestCase):
    def test_find_expired_and_expire(self):
        d = db(a=user(plan="p7", plan_expires=(NOW - timedelta(minutes=1)).isoformat()),
               b=user(plan="p7", plan_expires=(NOW + timedelta(minutes=1)).isoformat()),
               c=user(plan="life", plan_lifetime=True),
               e=user())
        self.assertEqual(pc.find_expired(d, NOW), ["a"])
        info = pc.expire_user(d["users"]["a"], NOW)
        self.assertEqual(info, {"plan": "p7", "trial": False})
        self.assertEqual(d["users"]["a"]["plan"], "free")
        self.assertEqual(pc.find_expired(d, NOW), [])
        self.assertEqual(d["users"]["a"]["transactions"][-1]["reason"], "expired")

    def test_exactly_at_expiry_is_expired(self):
        d = db(a=user(plan="p7", plan_expires=NOW.isoformat()))
        self.assertEqual(pc.find_expired(d, NOW), ["a"])

    def test_legacy_string_formats(self):
        d = db(a=user(plan="p7", plan_expires="2026-11-30T10:00:00Z"), b=user(plan="p7", plan_expires="2026-11-30 10:00:00"))
        self.assertEqual(sorted(pc.find_expired(d, NOW)), ["a", "b"])

    def test_reminder_window_and_once(self):
        d = db(a=user(plan="p7", plan_expires=(NOW + timedelta(hours=23, minutes=59)).isoformat()),
               b=user(plan="p7", plan_expires=(NOW + timedelta(hours=24, minutes=1)).isoformat()),
               c=user(plan="p7", plan_expires=(NOW - timedelta(minutes=1)).isoformat()))
        due = pc.find_due_reminders(d, NOW)
        self.assertEqual([r["uid"] for r in due], ["a"])
        self.assertEqual(due[0]["plan"], "p7")
        pc.mark_reminded(d, "a", due[0]["expires"])
        self.assertNotIn("a", [r["uid"] for r in pc.find_due_reminders(d, NOW + timedelta(minutes=30))])  # only once
        # b enters the window later and is reminded then
        self.assertEqual([r["uid"] for r in pc.find_due_reminders(d, NOW + timedelta(minutes=5))], ["b"])

    def test_renewal_allows_new_reminder(self):
        d = db(a=user(plan="p7", plan_expires=(NOW + timedelta(hours=10)).isoformat()))
        pc.mark_reminded(d, "a", pc.find_due_reminders(d, NOW)[0]["expires"])
        pc.activate_plan(d["users"]["a"], "p7", 1, NOW)            # extended by 1 day -> new expiry, marker reset
        self.assertEqual(len(pc.find_due_reminders(d, NOW + timedelta(hours=20))), 1)

    def test_restart_safe_marker_is_plain_data(self):
        d = db(a=user(plan="p7", plan_expires=(NOW + timedelta(hours=5)).isoformat()))
        pc.mark_reminded(d, "a", pc.find_due_reminders(d, NOW)[0]["expires"])
        d2 = copy.deepcopy(d)                                       # "restart": state comes only from stored data
        self.assertEqual(pc.find_due_reminders(d2, NOW), [])


class TrialTests(unittest.TestCase):
    def test_trial_once(self):
        d = db(a=user())
        ok, code, info = pc.start_trial(d, "a", 2, NOW)
        self.assertTrue(ok)
        u = d["users"]["a"]
        self.assertEqual(u["plan"], "trial")
        self.assertEqual(pc.parse_dt(u["trial_started_at"]), NOW)
        self.assertEqual(pc.parse_dt(u["trial_ends_at"]), NOW + timedelta(days=2))
        self.assertEqual(pc.start_trial(d, "a", 2, NOW)[:2], (False, "used"))

    def test_trial_not_repeatable_after_record_reset(self):
        d = db(a=user())
        pc.start_trial(d, "a", 2, NOW)
        d["users"]["a"] = user()                                    # record recreated -> flag lost
        self.assertEqual(pc.start_trial(d, "a", 2, NOW)[:2], (False, "used"))   # global list still blocks

    def test_trial_blocked_with_active_paid_plan(self):
        d = db(a=user(plan="p30", plan_expires=(NOW + timedelta(days=5)).isoformat()))
        self.assertEqual(pc.start_trial(d, "a", 2, NOW)[:2], (False, "has_plan"))

    def test_trial_expiry_flagged(self):
        d = db(a=user())
        pc.start_trial(d, "a", 2, NOW)
        self.assertTrue(pc.expire_user(d["users"]["a"], NOW + timedelta(days=3))["trial"])


class ReferralTests(unittest.TestCase):
    def test_reward_once(self):
        d = db(**{"10": user(), "11": user()})
        self.assertEqual(pc.referral_register(d, "11", "10", 20, now=NOW), (True, "ok", 20.0))
        self.assertEqual(pc.referral_register(d, "11", "10", 20, now=NOW)[1], "duplicate")
        r = d["users"]["10"]
        self.assertEqual((r["wallet"], r["ref_count"], r["referral_earnings"], r["bot_slots_bonus"]), (20, 1, 20, 1))
        self.assertEqual(r["referrals"][0]["uid"], "11" and r["referrals"][0]["uid"])
        self.assertEqual(r["coin_history"][-1]["kind"], "referral")

    def test_other_referrer_cannot_claim_same_user(self):
        d = db(**{"10": user(), "12": user(), "11": user()})
        pc.referral_register(d, "11", "10", 20)
        self.assertEqual(pc.referral_register(d, "11", "12", 20)[1], "duplicate")
        self.assertEqual(d["users"]["12"]["wallet"], 0)

    def test_self_referral(self):
        d = db(**{"13": user()})
        self.assertEqual(pc.referral_register(d, "13", "13", 20)[1], "self")

    def test_zero_reward_still_records(self):
        d = db(**{"10": user(), "11": user()})
        self.assertEqual(pc.referral_register(d, "11", "10", 0)[2], 0.0)
        self.assertEqual(d["users"]["10"]["ref_count"], 1); self.assertEqual(d["users"]["10"]["wallet"], 0)

    def test_summary_shows_referral_coins(self):
        d = db(**{"10": user(), "11": user()})
        pc.referral_register(d, "11", "10", 12.5)
        self.assertEqual(pc.coin_summary(d["users"]["10"])["referral"], 12.5)


class MigrationTests(unittest.TestCase):
    def legacy(self):
        return {"users": {"1": {"wallet": "40", "referrals": [2, 3], "ref_count": 2, "trial_used": True, "plan": "pro"},
                          "2": {"wallet": 0, "ref_by": 1, "joined": "2026-01-01"},
                          "4": {"wallet": -5, "ref_by": 1, "joined": "2026-02-01"}},
                "bots": {"b1": {"owner": 1}}, "payments": [{"id": "x", "status": "approved"}]}

    def test_additive_and_idempotent(self):
        d = self.legacy()
        before = copy.deepcopy(d)
        pc.migrate_db(d)
        snap = copy.deepcopy(d)
        pc.migrate_db(d)
        self.assertEqual(d, snap)                                   # idempotent
        self.assertEqual(d["bots"], before["bots"]); self.assertEqual(d["payments"], before["payments"])
        self.assertEqual(d["users"]["1"]["wallet"], 40.0)           # balance preserved (string -> number)
        self.assertEqual(d["users"]["1"]["plan"], "pro")
        self.assertEqual(d["users"]["4"]["wallet"], 0.0)            # negative repaired, never created
        self.assertIn("1", d["trial_used_ids"])
        self.assertEqual(sorted(str(r["uid"]) for r in d["users"]["1"]["referrals"]), ["2", "3", "4"])
        self.assertEqual(d["users"]["1"]["ref_count"], 3)
        # backfilled referrals pay nothing and block any future duplicate claim
        self.assertEqual(pc.referral_register(d, "2", "1", 20)[1], "duplicate")
        self.assertEqual(d["users"]["1"]["wallet"], 40.0)


if __name__ == "__main__":
    unittest.main()
