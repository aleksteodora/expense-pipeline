"""Every number and interpretation of the expense policy, in one place."""
from decimal import Decimal

MEAL_LIMIT = Decimal("30.00")
CLIENT_MEAL_LIMIT = Decimal("80.00")
NIGHT_LIMIT = Decimal("120.00")
AUTO_APPROVAL_LIMIT = Decimal("200.00")   # rule 4: "up to and including"
AMOUNT_TOLERANCE = Decimal("0.00")        # rule 8: the amounts must match exactly

CATEGORIES = ("meal", "transport", "accommodation", "equipment",
              "software", "services", "other")
# "other" is not named by rule 4; it is capped too, as the conservative reading.
CAPPED_CATEGORIES = ("equipment", "software", "services", "other")
