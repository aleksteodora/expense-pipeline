"""The policy's numbers come from policy.json; its interpretations are listed here."""
import json
from decimal import Decimal
from pathlib import Path

POLICY_FILE = Path(__file__).resolve().parent.parent / "policy.json"
_LIMITS = {name: Decimal(value)
           for name, value in json.loads(POLICY_FILE.read_text(encoding="utf-8")).items()}

MEAL_LIMIT = _LIMITS["meal_limit_eur"]
CLIENT_MEAL_LIMIT = _LIMITS["client_meal_limit_eur"]
NIGHT_LIMIT = _LIMITS["night_limit_eur"]
AUTO_APPROVAL_LIMIT = _LIMITS["auto_approval_limit_eur"]   # rule 4: "up to and including"
AMOUNT_TOLERANCE = _LIMITS["amount_tolerance_eur"]         # rule 8

CATEGORIES = ("meal", "transport", "accommodation", "equipment",
              "software", "services", "other")
# "other" is not named by rule 4; it is capped too, as the conservative reading.
CAPPED_CATEGORIES = ("equipment", "software", "services", "other")
