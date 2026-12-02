import random
import time

import pytest

from shop import PriceCache, apply_coupon, cart_total, recommended, shipping_fee, split_bill


class TestCart:
    def test_total(self):
        assert cart_total({"pen": 2, "notebook": 1}) == 100

    @pytest.mark.parametrize("qty", [1, 5, 10])
    def test_total_scales(self, qty):
        assert cart_total({"bag": qty}) == 900 * qty

    def test_coupon(self):
        assert apply_coupon(1000, "SAVE10") == 900
        assert apply_coupon(1000, "BOGUS") == 1000


def test_free_shipping_over_500():
    assert shipping_fee(900) == 0        # breaks for real from build 6: a regression, not a flake


def test_paid_shipping_under_500():
    assert shipping_fee(100) == 49


def test_price_cache_ready():
    cache = PriceCache()
    time.sleep(0.05)                     # FLAKY: fixed sleep races with a 0-60 ms background warm-up
    assert cache.ready, "price cache not warmed up after 50 ms"


def test_recommended_is_first_tag():
    assert recommended({"stationery", "school"}) == "stationery"   # FLAKY: relies on set ordering


def test_split_bill_random_group():
    people = random.randint(0, 12)       # FLAKY: random test data sometimes hits zero
    assert split_bill(1200, people) * people <= 1200
