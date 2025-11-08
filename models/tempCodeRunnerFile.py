# negotiator.py
"""
Real-time negotiator with dynamic target floors based on investor ranges.
- If investor suggests 12-15%  -> bot aims for 12%
- If investor suggests 15-18%  -> bot aims for 15%
- If investor suggests 18-21%  -> bot aims for 18%
- For values outside these ranges the bot generalizes to 3%-buckets (12 + 3*k)
- All other rules remain: monotonic borrower proposals, don't overwrite investor numeric with counters,
  final/short-negation handling, sanity caps, interactive runner.
"""

import re
import json
from typing import Dict, Any, List, Optional, Tuple

# -----------------------------
# Base configuration
# -----------------------------
BASE_MIN_FLOOR = 12.0       # baseline floor for 12-15 range
BUCKET_SIZE = 3.0           # bucket width (3%)
MAX_SANE_RATE = 100.0      # sanity cap for parsed rates
ACCEPT_CLOSE_DELTA = 0.3   # within this of the dynamic target consider acceptance
FINAL_KEYWORDS = [
    "final", "last", "take it or leave it", "best i can do", "that's my final", "no lower",
    "cannot go lower", "cant go lower", "only go till", "this is my final", "my final offer",
    "final offer", "i'm firm", "i'm firm on this"
]
SHORT_NEGATION_RE = re.compile(r"^\s*(no|nope|nah|cant|can't|cannot|not)\b", flags=re.IGNORECASE)


# -----------------------------
# Helpers
# -----------------------------
def extract_rate_and_tenure(text: str) -> Tuple[Optional[float], Optional[int]]:
    t = (text or "").lower()
    rate: Optional[float] = None
    months: Optional[int] = None

    m = re.search(r"(\d+(?:\.\d+)?)\s*%+", t)
    if m:
        try:
            r = float(m.group(1))
            if 0 < r < MAX_SANE_RATE:
                rate = r
        except ValueError:
            rate = None

    m2 = re.search(r"(\d{1,2})\s*(months|month|mos|mo|m)\b", t, flags=re.IGNORECASE)
    if m2:
        try:
            months = int(m2.group(1))
        except ValueError:
            months = None

    return rate, months


def investor_says_final(text: str) -> bool:
    t = (text or "").lower()
    return any(k in t for k in FINAL_KEYWORDS)


def parse_numeric_from_text(text: str) -> Optional[float]:
    m = re.search(r"(\d+(?:\.\d+)?)\s*%+", (text or "").lower())
    if not m:
        return None
    try:
        return float(m.group(1))
    except:
        return None


def find_last_investor_numeric(history: List[Dict[str, str]]) -> Optional[float]:
    for e in reversed(history):
        if e.get("from") == "investor":
            v = parse_numeric_from_text(e.get("text", ""))
            if v is not None:
                return float(v)
    return None


def pretty(s: str) -> str:
    return s


def compute_dynamic_floor(rate: float) -> float:
    """
    Compute dynamic target floor for a given investor rate.
    Rules:
     - Bucket size = 3%
     - Base floor at 12% for rates in [12,15)
     - For exact boundary values (15.0, 18.0, ...), treat them as LOWER bucket
       so 15.0 -> 12.0, 18.0 -> 15.0, etc.
    """
    BASE_MIN_FLOOR = 12.0
    BUCKET = 3.0

    if rate <= BASE_MIN_FLOOR:
        return BASE_MIN_FLOOR

    # if rate is exactly on a multiple boundary above BASE_MIN_FLOOR, map to previous bucket
    # (e.g., 15.0 -> 12.0)
    # use a tiny epsilon to avoid float rounding issues
    eps = 1e-9
    offset = rate - BASE_MIN_FLOOR
    # if offset is nearly an integer multiple of BUCKET, push it down by a tiny amount before floor division
    if abs((offset / BUCKET) - round(offset / BUCKET)) < eps:
        offset = max(0.0, offset - eps)

    k = int((offset) // BUCKET)
    return round(BASE_MIN_FLOOR + BUCKET * k, 2)



# -----------------------------
# Single negotiation round
# -----------------------------
def negotiate_round(
    investor_offer: Dict[str, Any],
    investor_message: str,
    history: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """
    Run one negotiation round. investor_offer represents the investor's last numeric (not bot counters).
    """
    if history is None:
        history = []

    # parse numeric info from investor message (only update investor_offer when investor provides numbers)
    parsed_rate, parsed_months = extract_rate_and_tenure(investor_message)
    if parsed_rate is not None:
        investor_offer["interest_annual_pct"] = parsed_rate
    if parsed_months is not None:
        investor_offer["tenure_months"] = parsed_months

    # investor_last_rate is the investor's last stated numeric (may be None)
    investor_last_rate = investor_offer.get("interest_annual_pct")
    try:
        investor_last_rate = float(investor_last_rate) if investor_last_rate is not None else None
    except Exception:
        investor_last_rate = None

    # append investor message to history
    history.append({"from": "investor", "text": investor_message})

    # 1) explicit final/firm -> prefer numeric in same message, else lookup last investor numeric
    if investor_says_final(investor_message):
        final_rate = parsed_rate if parsed_rate is not None else find_last_investor_numeric(history)
        if final_rate is not None:
            investor_offer["interest_annual_pct"] = final_rate
            msg = pretty(f"Understood — since you say this is your final offer at {final_rate}%, we accept.")
            history.append({"from": "borrower", "text": msg})
            return {"status": "accepted", "message": msg, "updated_offer": investor_offer, "history": history}
        else:
            ask_msg = pretty("I understand this is final — please confirm the percentage (e.g., '13.2%').")
            history.append({"from": "borrower", "text": ask_msg})
            return {"status": "continue", "message": ask_msg, "updated_offer": investor_offer, "history": history}

    # 2) short negation handling (e.g., "no") -> treat as rejecting bot counter but keep investor last numeric
    if SHORT_NEGATION_RE.match(investor_message.strip()):
        last_investor_numeric = None
        for e in reversed(history[:-1]):  # skip the current 'no'
            if e.get("from") == "investor":
                v = parse_numeric_from_text(e.get("text", ""))
                if v is not None:
                    last_investor_numeric = v
                    break
        if last_investor_numeric is not None:
            # if close to dynamic floor, accept; else ask to confirm final numeric
            dyn_floor = compute_dynamic_floor(last_investor_numeric)
            if (last_investor_numeric - dyn_floor) <= ACCEPT_CLOSE_DELTA:
                investor_offer["interest_annual_pct"] = last_investor_numeric
                msg = pretty(f"Understood — accepting your offer of {last_investor_numeric}%.")
                history.append({"from": "borrower", "text": msg})
                return {"status": "accepted", "message": msg, "updated_offer": investor_offer, "history": history}
            else:
                ask_msg = pretty(f"I see you're holding at {last_investor_numeric}%. If this is final, please say 'final {last_investor_numeric}%', otherwise confirm the number.")
                history.append({"from": "borrower", "text": ask_msg})
                return {"status": "continue", "message": ask_msg, "updated_offer": investor_offer, "history": history}
        else:
            ask_msg = pretty("Please specify your rate (e.g., '13.5%') so we can proceed.")
            history.append({"from": "borrower", "text": ask_msg})
            return {"status": "continue", "message": ask_msg, "updated_offer": investor_offer, "history": history}

    # 3) If no numeric yet, ask
    if investor_last_rate is None:
        ask_msg = pretty("Please provide an interest percentage (e.g., '13.5% for 6 months').")
        history.append({"from": "borrower", "text": ask_msg})
        return {"status": "continue", "message": ask_msg, "updated_offer": investor_offer, "history": history}

    # 4) compute dynamic target floor based on investor_last_rate
    dynamic_floor = compute_dynamic_floor(investor_last_rate)

    # 5) immediate acceptance if investor already at/below dynamic floor OR within ACCEPT_CLOSE_DELTA
    if investor_last_rate <= dynamic_floor or (investor_last_rate - dynamic_floor) <= ACCEPT_CLOSE_DELTA:
        investor_offer["interest_annual_pct"] = investor_last_rate
        msg = pretty(f"{investor_last_rate}% is acceptable relative to our target of {dynamic_floor}%. We accept.")
        history.append({"from": "borrower", "text": msg})
        return {"status": "accepted", "message": msg, "updated_offer": investor_offer, "history": history}

    # 6) Determine last borrower proposal to enforce monotonicity
    last_borrower_rate: Optional[float] = None
    for entry in reversed(history):
        if entry.get("from") == "borrower":
            last_num = parse_numeric_from_text(entry.get("text", ""))
            if last_num is not None:
                last_borrower_rate = float(last_num)
            break

    # 7) compute step and raw_proposed toward dynamic_floor
    diff = investor_last_rate - dynamic_floor
    if diff > 6.0:
        step = min(2.0, diff / 4.0)
    elif diff > 3.0:
        step = min(1.5, diff / 3.0)
    elif diff > 1.0:
        step = min(1.0, diff / 2.5)
    else:
        step = round(diff / 2.0, 2) if diff > 0.2 else 0.1

    raw_proposed = round(max(dynamic_floor, investor_last_rate - step), 2)

    # helper: find previous investor numeric before current message
    def find_prev_investor_numeric(hist: List[Dict[str, str]]) -> Optional[float]:
        for e in reversed(hist[:-1]):
            if e.get("from") == "investor":
                v = parse_numeric_from_text(e.get("text", ""))
                if v is not None:
                    return float(v)
        return None

    prev_investor_numeric = find_prev_investor_numeric(history)

    # 8) MONOTONICITY + special-case: if bot had explicitly asked for dynamic_floor previously and investor improves vs prev_investor_numeric -> accept investor numeric
    if last_borrower_rate is not None and raw_proposed < last_borrower_rate:
        if last_borrower_rate == dynamic_floor and prev_investor_numeric is not None:
            # if investor improved from previous numeric, accept investor's new numeric
            if investor_last_rate < prev_investor_numeric:
                investor_offer["interest_annual_pct"] = investor_last_rate
                msg = pretty(f"Understood — accepting your improved offer of {investor_last_rate}%.")
                history.append({"from": "borrower", "text": msg})
                return {"status": "accepted", "message": msg, "updated_offer": investor_offer, "history": history}
        # If investor close enough to last borrower rate, accept investor_last_rate
        if last_borrower_rate is not None and (investor_last_rate - last_borrower_rate) <= ACCEPT_CLOSE_DELTA:
            investor_offer["interest_annual_pct"] = investor_last_rate
            msg = pretty(f"Your offer of {investor_last_rate}% is close to our last proposal of {last_borrower_rate}%. We accept {investor_last_rate}%.")
            history.append({"from": "borrower", "text": msg})
            return {"status": "accepted", "message": msg, "updated_offer": investor_offer, "history": history}
        # otherwise re-propose last_borrower_rate (do not become more aggressive)
        proposed_rate = last_borrower_rate
        parsed_note = f"Can we settle at {proposed_rate}%?"
    else:
        proposed_rate = raw_proposed
        parsed_note = f"Can we settle at {proposed_rate}% (for the same tenure)?"

    # 9) sanity check — ensure proposed_rate is lower than investor_last_rate
    if proposed_rate >= investor_last_rate:
        msg = pretty(f"I cannot propose a lower rate than {investor_last_rate}%. Please confirm if you can go lower or if this is final.")
        history.append({"from": "borrower", "text": msg})
        return {"status": "continue", "message": msg, "updated_offer": investor_offer, "history": history}

    # 10) return bot counter (do NOT overwrite investor_offer)
    bot_msg = pretty(parsed_note)
    history.append({"from": "borrower", "text": bot_msg})
    return {"status": "continue", "message": bot_msg, "updated_offer": investor_offer, "history": history}


# -----------------------------
# Interactive runner
# -----------------------------
if __name__ == "__main__":
    print("=== Real-time negotiator (dynamic target floors) ===")
    print("Type investor messages (e.g. 'I can do 13.5% for 6 months', 'my final is 13.2%', or 'no').")
    print("Type 'exit' to quit.\n")

    current_offer: Dict[str, Any] = {"interest_annual_pct": None, "tenure_months": None, "investor_id": "INV1"}
    history: List[Dict[str, str]] = []

    while True:
        inv_msg = input("👤 Investor: ").strip()
        if not inv_msg:
            continue
        if inv_msg.lower() in ("exit", "quit", "q"):
            print("Exiting.")
            break

        result = negotiate_round(current_offer, inv_msg, history)
        current_offer = result["updated_offer"]
        history = result["history"]

        print(f"🤖 Bot: {result['message']}\n")

        if result["status"] == "accepted":
            print("✅ Negotiation accepted. Final terms:")
            print(json.dumps(current_offer, indent=2))
            break
        elif result["status"] == "rejected":
            print("❌ Negotiation rejected.")
            break
