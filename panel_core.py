"""panel_core.py — pure business logic for the hosting panel.

Kept free of Telegram / network / file access so it can be unit-tested and so
every money-or-time decision lives in exactly one place (same idea as
coupon_core.py).  All functions work on the in-memory database dict `d`
(the same structure main.py loads with db_load()) and never save it: the
caller saves once, which keeps each business operation atomic.

Conventions
-----------
* All timestamps are stored as timezone-aware UTC ISO strings.  Legacy values
  (naive, or ending in "Z") are accepted everywhere and read as UTC.
* The existing user field ``wallet`` now holds the user's COIN balance
  (1 coin == Rs 1 by default, see ``coins_per_inr`` setting in main.py).  The
  field name is unchanged so old data and old admin tools keep working.
* Every coin movement is written to ``user["coin_history"]`` and carries an
  optional idempotency key (``kind:ref_id``) kept in ``user["coin_refs"]`` so
  the same transaction can never be credited/debited twice.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

IST_OFFSET_MIN = 330
COIN_HISTORY_CAP = 1000
COIN_REF_CAP = 5000
PLAN_KEY_RE = re.compile(r"^[a-z0-9]{2,12}$")
RESERVED_PLAN_KEYS = {"free", "trial"}
SCHEMA_VERSION = 2


# ───────────────────────────── time helpers ─────────────────────────────

def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_dt(value: Any) -> Optional[datetime]:
    """Parse str/datetime into an aware UTC datetime (naive → UTC)."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, datetime):
            dt = value
        else:
            dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def to_iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


def fmt_local(value: Any, offset_min: int = IST_OFFSET_MIN) -> str:
    """Human date in the panel timezone (default IST), e.g. '05 Dec 2026, 02:30 PM IST'."""
    dt = parse_dt(value)
    if not dt:
        return "—"
    local = dt.astimezone(timezone(timedelta(minutes=int(offset_min))))
    label = "IST" if int(offset_min) == IST_OFFSET_MIN else "UTC%+03d:%02d" % divmod(int(offset_min), 60)
    return local.strftime("%d %b %Y, %I:%M %p") + " " + label


def human_left(delta: timedelta) -> str:
    secs = max(0, int(delta.total_seconds()))
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    return f"{m}m"


# ───────────────────────────── coins / wallet ─────────────────────────────

def _money(x: Any) -> float:
    v = float(x)
    if not math.isfinite(v):
        raise ValueError("non-finite")
    return round(v, 2)


def fmt_coins(x: Any) -> str:
    try:
        v = round(float(x), 2)
    except (TypeError, ValueError):
        return "0"
    return str(int(v)) if v == int(v) else f"{v:.2f}"


def coin_balance(u: Dict[str, Any]) -> float:
    try:
        return round(float(u.get("wallet", 0) or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _push(u: Dict[str, Any], entry: Dict[str, Any], key: Optional[str]) -> None:
    hist = u.setdefault("coin_history", [])
    hist.append(entry)
    if len(hist) > COIN_HISTORY_CAP:
        del hist[: len(hist) - COIN_HISTORY_CAP]
    if key:
        refs = u.setdefault("coin_refs", [])
        refs.append(key)
        if len(refs) > COIN_REF_CAP:
            del refs[: len(refs) - COIN_REF_CAP]


def _tx_id(u: Dict[str, Any]) -> str:
    return "ct%05d" % (len(u.get("coin_history", [])) + 1)


def coin_credit(d: Dict[str, Any], uid: Any, amount: Any, kind: str, ref_id: Optional[str] = None,
                note: str = "", now: Optional[datetime] = None) -> Tuple[bool, str, float]:
    """Add coins. Returns (ok, code, balance). code: ok|no_user|invalid|duplicate."""
    u = d.get("users", {}).get(str(uid))
    if u is None:
        return False, "no_user", 0.0
    try:
        amt = _money(amount)
    except (TypeError, ValueError):
        return False, "invalid", coin_balance(u)
    if amt <= 0:
        return False, "invalid", coin_balance(u)
    key = f"{kind}:{ref_id}" if ref_id not in (None, "") else None
    if key and key in u.get("coin_refs", []):
        return False, "duplicate", coin_balance(u)
    bal = round(coin_balance(u) + amt, 2)
    u["wallet"] = bal
    _push(u, {"id": _tx_id(u), "ts": to_iso(now or utcnow()), "type": "credit", "kind": kind,
              "amount": amt, "balance": bal, "ref": ref_id, "note": note[:200]}, key)
    return True, "ok", bal


def coin_debit(d: Dict[str, Any], uid: Any, amount: Any, kind: str, ref_id: Optional[str] = None,
               note: str = "", now: Optional[datetime] = None) -> Tuple[bool, str, float]:
    """Remove coins; never goes below zero. code: ok|no_user|invalid|duplicate|insufficient."""
    u = d.get("users", {}).get(str(uid))
    if u is None:
        return False, "no_user", 0.0
    try:
        amt = _money(amount)
    except (TypeError, ValueError):
        return False, "invalid", coin_balance(u)
    if amt <= 0:
        return False, "invalid", coin_balance(u)
    key = f"{kind}:{ref_id}" if ref_id not in (None, "") else None
    if key and key in u.get("coin_refs", []):
        return False, "duplicate", coin_balance(u)
    cur = coin_balance(u)
    if cur + 1e-9 < amt:
        return False, "insufficient", cur
    bal = round(cur - amt, 2)
    u["wallet"] = bal
    _push(u, {"id": _tx_id(u), "ts": to_iso(now or utcnow()), "type": "debit", "kind": kind,
              "amount": amt, "balance": bal, "ref": ref_id, "note": note[:200]}, key)
    return True, "ok", bal


def coin_admin_adjust(d: Dict[str, Any], uid: Any, mode: str, value: Any, admin_uid: Any,
                      now: Optional[datetime] = None) -> Tuple[bool, str, float, float]:
    """Admin '+', '-' or '=' change. Returns (ok, code, old_balance, new_balance). Floors at 0."""
    u = d.get("users", {}).get(str(uid))
    if u is None:
        return False, "no_user", 0.0, 0.0
    try:
        v = _money(value)
    except (TypeError, ValueError):
        return False, "invalid", 0.0, 0.0
    if v < 0:
        return False, "invalid", coin_balance(u), coin_balance(u)
    old = coin_balance(u)
    if mode == "+":
        new = round(old + v, 2)
    elif mode == "-":
        new = round(max(0.0, old - v), 2)
    elif mode == "=":
        new = v
    else:
        return False, "invalid", old, old
    delta = round(new - old, 2)
    u["wallet"] = new
    if delta != 0:
        _push(u, {"id": _tx_id(u), "ts": to_iso(now or utcnow()), "type": "credit" if delta > 0 else "debit",
                  "kind": "admin_adjust", "amount": abs(delta), "balance": new, "ref": None,
                  "note": f"Admin {admin_uid} ({mode}{fmt_coins(v)})"}, None)
    return True, "ok", old, new


def coin_price_after_discount(price_inr: Any, price_coins: Any, final_inr: Any) -> float:
    """Coin price after a coupon.

    The existing coupon engine works on the plan's INR price.  The coin price
    gets the *same proportional discount*, so a 20 % coupon is 20 % off in coins
    and a fixed coupon is scaled by how much of the INR price it removes.
    """
    pi, pc, fi = float(price_inr or 0), float(price_coins or 0), float(final_inr or 0)
    if pi <= 0:
        return round(max(0.0, pc), 2)
    ratio = max(0.0, min(1.0, fi / pi))
    return round(pc * ratio, 2)


def coin_summary(u: Dict[str, Any]) -> Dict[str, float]:
    """Totals per kind for statements."""
    out: Dict[str, float] = {"in": 0.0, "out": 0.0, "referral": 0.0, "topup": 0.0, "purchase": 0.0}
    for h in u.get("coin_history", []):
        amt = float(h.get("amount", 0) or 0)
        if h.get("type") == "credit":
            out["in"] += amt
        else:
            out["out"] += amt
        if h.get("kind") in ("referral", "topup", "purchase"):
            out[h["kind"]] += amt
    return {k: round(v, 2) for k, v in out.items()}


# ───────────────────────────── plans ─────────────────────────────

def valid_plan_key(key: str) -> bool:
    return bool(PLAN_KEY_RE.match(key or "")) and key not in RESERVED_PLAN_KEYS


def normalize_plan(key: str, raw: Optional[Dict[str, Any]], defaults: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    base: Dict[str, Any] = dict(defaults or {})
    base.update(raw or {})

    def _f(name: str, default: float) -> float:
        try:
            v = float(base.get(name, default))
            return v if math.isfinite(v) else default
        except (TypeError, ValueError):
            return default

    price = max(0.0, round(_f("price", 0), 2))
    price_coins = base.get("price_coins")
    price_coins = price if price_coins in (None, "") else max(0.0, round(_f("price_coins", price), 2))
    days = int(_f("days", 30))
    days = 0 if key == "free" else max(1, days)
    sale_until = to_iso(parse_dt(base.get("sale_until"))) if base.get("sale_until") else None
    return {
        "name": (str(base.get("name") or key.title()).strip() or key.title())[:32],
        "max_bots": max(0, int(_f("max_bots", 1))),
        "ram": max(16, int(_f("ram", 256))),
        "auto_restart": bool(base.get("auto_restart", True)),
        "price": int(price) if price == int(price) else price,
        "price_coins": int(price_coins) if price_coins == int(price_coins) else price_coins,
        "days": days,
        "description": str(base.get("description") or "")[:300],
        "enabled": bool(base.get("enabled", True)),
        "hidden": bool(base.get("hidden", False)),
        "deleted": bool(base.get("deleted", False)),
        "sale_until": sale_until,
    }


def plan_on_sale(plan: Optional[Dict[str, Any]], now: Optional[datetime] = None) -> Tuple[bool, str]:
    """Can this plan be bought right now? Returns (ok, reason)."""
    if not plan:
        return False, "Plan not found."
    if plan.get("hidden") or plan.get("deleted"):
        return False, "This plan is not available."
    if not plan.get("enabled", True):
        return False, "This plan is currently disabled by admin."
    until = parse_dt(plan.get("sale_until"))
    if until and until <= (now or utcnow()):
        return False, "This plan is no longer on sale."
    return True, ""


def parse_plan_field(field: str, text: str) -> Tuple[bool, Any]:
    """Validate admin text input for one plan field. Returns (ok, value_or_error)."""
    t = (text or "").strip()
    try:
        if field == "name":
            if not 1 <= len(t) <= 32:
                return False, "Name must be 1–32 characters."
            return True, t
        if field in ("price", "price_coins"):
            v = round(float(t), 2)
            if v < 0 or v > 1_000_000 or not math.isfinite(v):
                return False, "Enter a number between 0 and 1000000."
            return True, v
        if field == "days":
            v = int(t)
            if not 1 <= v <= 36500:
                return False, "Days must be a whole number from 1 to 36500."
            return True, v
        if field == "max_bots":
            v = int(t)
            if not 0 <= v <= 1000:
                return False, "Bot limit must be a whole number from 0 to 1000."
            return True, v
        if field == "ram":
            v = int(t)
            if not 16 <= v <= 65536:
                return False, "RAM must be 16–65536 MB."
            return True, v
        if field == "description":
            return True, "" if t == "-" else t[:300]
        if field == "sale_until":
            if t in ("-", "", "0", "none", "None"):
                return True, None
            day = datetime.strptime(t, "%Y-%m-%d")
            end_ist = day.replace(hour=23, minute=59, second=59, tzinfo=timezone(timedelta(minutes=IST_OFFSET_MIN)))
            return True, to_iso(end_ist)
    except (TypeError, ValueError):
        return False, "Invalid value."
    return False, "Unknown field."


# ───────────────────────────── activation / expiry ─────────────────────────────

def plan_is_active(u: Dict[str, Any], now: Optional[datetime] = None) -> bool:
    if u.get("plan") in (None, "free") or u.get("plan_lifetime"):
        return True
    exp = parse_dt(u.get("plan_expires"))
    return bool(exp and exp > (now or utcnow()))


def has_paid_or_trial_running(u: Dict[str, Any], now: Optional[datetime] = None) -> bool:
    return u.get("plan") not in (None, "free") and plan_is_active(u, now)


def purchase_blocker(u: Dict[str, Any], plan_key: str, now: Optional[datetime] = None) -> Optional[str]:
    """None if the user may buy `plan_key`, else a clear message."""
    if u.get("plan") == plan_key and u.get("plan_lifetime"):
        return "You already own this plan for lifetime."
    return None


def activate_plan(u: Dict[str, Any], plan_key: str, days: Any, now: Optional[datetime] = None,
                  lifetime: bool = False) -> Dict[str, Any]:
    """Apply a plan to a user record.

    RULE (stated to users at checkout):
      * same plan still running  -> new days are ADDED after the current expiry
      * different plan / expired -> new plan starts NOW (remaining days of the
        old, different plan are not carried over)
      * a lifetime plan is never shortened by buying the same plan again
    """
    now = now or utcnow()
    cur_plan = u.get("plan", "free")
    cur_exp = parse_dt(u.get("plan_expires"))
    cur_active = cur_plan not in (None, "free") and bool(u.get("plan_lifetime") or (cur_exp and cur_exp > now))
    previous = cur_plan if cur_active else None

    if lifetime:
        mode, expires = "lifetime", None
    elif cur_active and cur_plan == plan_key and u.get("plan_lifetime"):
        return {"mode": "already_lifetime", "previous_plan": previous, "expires": None, "lifetime": True}
    elif cur_active and cur_plan == plan_key and cur_exp:
        mode, expires = "extended", cur_exp + timedelta(days=float(days))
    else:
        mode = "replaced" if cur_active else "fresh"
        expires = now + timedelta(days=float(days))

    u["plan"] = plan_key
    if lifetime:
        u["plan_lifetime"] = True
        u["plan_expires"] = None
    else:
        u.pop("plan_lifetime", None)
        u["plan_expires"] = to_iso(expires)
    if mode != "extended" or not u.get("plan_started"):
        u["plan_started"] = to_iso(now)
    u["last_expiry_warn"] = -1
    u["expiry_reminded_for"] = None
    return {"mode": mode, "previous_plan": previous, "expires": to_iso(expires), "lifetime": lifetime}


def find_expired(d: Dict[str, Any], now: Optional[datetime] = None) -> List[str]:
    now = now or utcnow()
    out: List[str] = []
    for uid, u in d.get("users", {}).items():
        if u.get("plan") in (None, "free") or u.get("plan_lifetime"):
            continue
        exp = parse_dt(u.get("plan_expires"))
        if exp is None or exp <= now:
            out.append(uid)
    return out


def expire_user(u: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
    """Downgrade to free. Bot files/data are NOT touched here (or anywhere in expiry)."""
    now = now or utcnow()
    old = u.get("plan")
    u["plan"] = "free"
    u["plan_expires"] = None
    for k in ("plan_lifetime", "coupon_bot_slots", "coupon_bot_slots_until"):
        u.pop(k, None)
    u["last_expired_plan"] = old
    u["last_expired_at"] = to_iso(now)
    u["expiry_reminded_for"] = None
    u.setdefault("transactions", []).append(
        {"type": "downgrade", "ts": to_iso(now), "from_plan": old, "reason": "expired"})
    return {"plan": old, "trial": old == "trial"}


def find_due_reminders(d: Dict[str, Any], now: Optional[datetime] = None, lead_hours: float = 24) -> List[Dict[str, Any]]:
    """Users whose plan ends within `lead_hours` and who have NOT yet been
    reminded for that exact expiry timestamp (so the reminder goes out once)."""
    now = now or utcnow()
    lead = timedelta(hours=lead_hours)
    out: List[Dict[str, Any]] = []
    for uid, u in d.get("users", {}).items():
        if u.get("plan") in (None, "free") or u.get("plan_lifetime"):
            continue
        exp = parse_dt(u.get("plan_expires"))
        if exp is None or exp <= now or (exp - now) > lead:
            continue
        exp_iso = to_iso(exp)
        if u.get("expiry_reminded_for") == exp_iso:
            continue
        out.append({"uid": uid, "plan": u.get("plan"), "expires": exp_iso, "left": exp - now})
    return out


def mark_reminded(d: Dict[str, Any], uid: Any, expires_iso: str) -> None:
    u = d.get("users", {}).get(str(uid))
    if u is not None:
        u["expiry_reminded_for"] = expires_iso


# ───────────────────────────── free trial ─────────────────────────────

def trial_eligibility(d: Dict[str, Any], uid: Any, now: Optional[datetime] = None) -> Tuple[bool, str]:
    u = d.get("users", {}).get(str(uid))
    if u is None:
        return False, "no_user"
    if u.get("trial_used") or str(uid) in {str(x) for x in d.get("trial_used_ids", [])}:
        return False, "used"
    if has_paid_or_trial_running(u, now):
        return False, "has_plan"
    return True, "ok"


def start_trial(d: Dict[str, Any], uid: Any, days: Any, now: Optional[datetime] = None) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    now = now or utcnow()
    ok, code = trial_eligibility(d, uid, now)
    if not ok:
        return False, code, None
    u = d["users"][str(uid)]
    u["trial_used"] = True
    ids = d.setdefault("trial_used_ids", [])
    if str(uid) not in {str(x) for x in ids}:
        ids.append(str(uid))
    info = activate_plan(u, "trial", days, now)
    u["trial_started_at"] = to_iso(now)
    u["trial_ends_at"] = info["expires"]
    return True, "ok", info


# ───────────────────────────── referral ─────────────────────────────

def referral_register(d: Dict[str, Any], new_uid: Any, ref_uid: Any, reward: Any = 0, slot_bonus: int = 1,
                      now: Optional[datetime] = None) -> Tuple[bool, str, float]:
    """Record a referral and pay the reward in coins — at most once per new user."""
    now = now or utcnow()
    users = d.get("users", {})
    new_u, ref_u = users.get(str(new_uid)), users.get(str(ref_uid))
    if new_u is None or ref_u is None:
        return False, "no_user", 0.0
    if str(new_uid) == str(ref_uid):
        return False, "self", 0.0
    claims = d.setdefault("referral_claims", {})
    if str(new_uid) in claims:
        return False, "duplicate", 0.0
    try:
        reward_amt = max(0.0, _money(reward or 0))
    except (TypeError, ValueError):
        reward_amt = 0.0
    claims[str(new_uid)] = {"ref": int(ref_uid), "ts": to_iso(now)}
    ref_u.setdefault("referrals", []).append({"uid": int(new_uid), "ts": to_iso(now), "reward": reward_amt})
    ref_u["ref_count"] = int(ref_u.get("ref_count", 0) or 0) + 1
    ref_u["ref_credit"] = int(ref_u.get("ref_credit", 0) or 0) + 1
    ref_u["bot_slots_bonus"] = int(ref_u.get("bot_slots_bonus", 0) or 0) + int(slot_bonus)
    paid = 0.0
    if reward_amt > 0:
        ok, _code, _bal = coin_credit(d, ref_uid, reward_amt, "referral", ref_id=str(new_uid),
                                      note=f"Referral reward: user {new_uid}", now=now)
        if ok:
            paid = reward_amt
            ref_u["referral_earnings"] = round(float(ref_u.get("referral_earnings", 0) or 0) + reward_amt, 2)
    return True, "ok", paid


# ───────────────────────────── migration ─────────────────────────────

def migrate_db(d: Dict[str, Any]) -> Dict[str, int]:
    """Idempotent, additive migration. Never deletes users/bots/payments and never
    changes a balance. Returns counters of what was touched."""
    stats = {"users": 0, "wallet_fixed": 0, "referrals_backfilled": 0, "trial_ids": 0}
    users = d.setdefault("users", {})
    d.setdefault("referral_claims", {})
    d.setdefault("trial_used_ids", [])
    known_trial = {str(x) for x in d["trial_used_ids"]}
    for uid, u in users.items():
        stats["users"] += 1
        try:
            w = round(float(u.get("wallet", 0) or 0), 2)
        except (TypeError, ValueError):
            w = 0.0
        if w < 0:
            w = 0.0
        if u.get("wallet") != w:
            u["wallet"] = w
            stats["wallet_fixed"] += 1
        u.setdefault("coin_history", [])
        u.setdefault("coin_refs", [])
        refs = u.get("referrals")
        if isinstance(refs, list):
            fixed = []
            for r in refs:
                if isinstance(r, dict):
                    fixed.append(r)
                else:
                    try:
                        fixed.append({"uid": int(r), "ts": None, "reward": 0.0, "legacy": True})
                    except (TypeError, ValueError):
                        continue
            u["referrals"] = fixed
        if u.get("trial_used") and uid not in known_trial:
            d["trial_used_ids"].append(uid)
            known_trial.add(uid)
            stats["trial_ids"] += 1
    # Back-fill referrer lists from the old `ref_by` link without paying anything.
    for uid, u in users.items():
        rb = u.get("ref_by")
        if not rb or str(rb) not in users or str(rb) == uid:
            continue
        if uid not in d["referral_claims"]:
            d["referral_claims"][uid] = {"ref": int(rb), "ts": u.get("joined"), "legacy": True}
        ref_u = users[str(rb)]
        lst = ref_u.setdefault("referrals", [])
        if not any(str(r.get("uid")) == uid for r in lst):
            lst.append({"uid": int(uid), "ts": u.get("joined"), "reward": 0.0, "legacy": True})
            stats["referrals_backfilled"] += 1
    for _uid, u in users.items():
        if u.get("referrals") and int(u.get("ref_count", 0) or 0) < len(u["referrals"]):
            u["ref_count"] = len(u["referrals"])
    d["_schema_version"] = SCHEMA_VERSION
    return stats
