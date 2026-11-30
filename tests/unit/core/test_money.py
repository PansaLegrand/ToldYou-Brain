from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from toldyou_brain.core import PENNY, SUB_PENNY, Rounding, floor_shares, round_to_tick, tick_size
from toldyou_brain.core import to_decimal as to_dec

prices = st.decimals(min_value="0.0001", max_value="100000", places=4, allow_nan=False)
notionals = st.decimals(min_value="0", max_value="10000000", places=2, allow_nan=False)


class TestToDecimal:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [("1.10", Decimal("1.10")), (5, Decimal(5)), (Decimal("0.3"), Decimal("0.3"))],
    )
    def test_accepts_exact_inputs(self, raw: object, expected: Decimal) -> None:
        assert to_dec(raw) == expected

    @pytest.mark.parametrize("raw", [0.1, True, None, [1]])
    def test_rejects_floats_bools_and_other_types(self, raw: object) -> None:
        with pytest.raises(TypeError):
            to_dec(raw)

    @pytest.mark.parametrize("raw", ["abc", "NaN", "Infinity", Decimal("Infinity")])
    def test_rejects_non_finite_or_garbage(self, raw: object) -> None:
        with pytest.raises(ValueError, match="decimal number"):
            to_dec(raw)


class TestTicks:
    def test_tick_size_boundaries(self) -> None:
        assert tick_size(Decimal("1.00")) == PENNY
        assert tick_size(Decimal("0.9999")) == SUB_PENNY

    def test_tick_size_rejects_non_positive(self) -> None:
        with pytest.raises(ValueError, match="positive"):
            tick_size(Decimal(0))

    @pytest.mark.parametrize(
        ("price", "rounding", "expected"),
        [
            ("231.507", Rounding.DOWN, "231.50"),
            ("231.501", Rounding.UP, "231.51"),
            ("231.505", Rounding.NEAREST, "231.50"),
            ("0.12345", Rounding.DOWN, "0.1234"),
        ],
    )
    def test_round_to_tick(self, price: str, rounding: Rounding, expected: str) -> None:
        assert round_to_tick(Decimal(price), rounding) == Decimal(expected)

    def test_round_to_tick_rejects_rounding_to_zero(self) -> None:
        with pytest.raises(ValueError, match="non-positive"):
            round_to_tick(Decimal("0.00004"), Rounding.DOWN)

    @given(prices)
    def test_down_never_exceeds_and_up_never_undercuts(self, price: Decimal) -> None:
        assert round_to_tick(price, Rounding.UP) >= price
        if price >= SUB_PENNY:
            assert round_to_tick(price, Rounding.DOWN) <= price

    @given(st.decimals(min_value="1", max_value="100000", places=6, allow_nan=False))
    def test_result_is_on_grid_above_one_dollar(self, price: Decimal) -> None:
        snapped = round_to_tick(price, Rounding.DOWN)
        assert snapped % PENNY == 0


class TestFloorShares:
    def test_examples(self) -> None:
        assert floor_shares(Decimal("10000"), Decimal("231.50")) == 43
        assert floor_shares(Decimal("0"), Decimal("10")) == 0
        assert floor_shares(Decimal("-5"), Decimal("10")) == 0

    def test_rejects_non_positive_price(self) -> None:
        with pytest.raises(ValueError, match="positive"):
            floor_shares(Decimal(100), Decimal(0))

    @given(notionals, prices)
    def test_never_overspends_and_never_leaves_a_whole_share(
        self, notional: Decimal, price: Decimal
    ) -> None:
        shares = floor_shares(notional, price)
        assert shares >= 0
        assert shares * price <= notional
        assert (shares + 1) * price > notional
