"""A tiny shop module for the demo suite."""
import os
import random
import threading
import time

PRICES = {"pen": 20, "notebook": 60, "bag": 900}


def cart_total(items: dict[str, int]) -> int:
    return sum(PRICES[k] * q for k, q in items.items())


def shipping_fee(total: int) -> int:
    # the "regression": from build 6 on, someone changed the free-shipping threshold by mistake
    threshold = 5000 if int(os.environ.get("DEMO_BUILD", "0")) >= 6 else 500
    return 0 if total >= threshold else 49


def apply_coupon(total: int, code: str) -> int:
    return total - total // 10 if code == "SAVE10" else total


class PriceCache:
    """Warms up in a background thread: callers that don't wait for it properly race with it."""

    def __init__(self):
        self.ready = False
        threading.Thread(target=self._warm, daemon=True).start()

    def _warm(self):
        time.sleep(random.uniform(0.0, 0.06))
        self.ready = True


def recommended(tags: set[str]) -> str:
    return next(iter(tags))          # set order depends on PYTHONHASHSEED, which changes every process


def split_bill(total: int, people: int) -> int:
    return total // people
