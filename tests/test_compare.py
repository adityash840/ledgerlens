from app.evals.compare import results_match


def test_identical():
    assert results_match([["a", 1.0]], [["a", 1.0]])[0]


def test_column_order_aliases_and_extra_columns_tolerated():
    gold = [["North", 100.0], ["South", 200.0]]
    pred = [[2, 200.004, "south"], [5, 100.0, "North"]]
    assert results_match(gold, pred)[0]


def test_row_order_only_when_it_matters():
    gold = [["a", 2], ["b", 1]]
    pred = [["b", 1], ["a", 2]]
    assert results_match(gold, pred)[0]
    assert not results_match(gold, pred, order_matters=True)[0]


def test_wrong_numbers_and_missing_rows_fail():
    assert not results_match([["a", 100.0]], [["a", 112.0]])[0]
    assert not results_match([["a", 1], ["b", 2]], [["a", 1]])[0]
    assert not results_match([["a", 1, 5]], [["a", 1]])[0]


def test_rounding_tolerance_is_relative_for_big_numbers():
    assert results_match([[123456789.0]], [[123456789.4]])[0]
    assert results_match([[12.35]], [[12.3456]])[0]


def test_column_pairs_must_hold_together():
    # Each column alone has matching values, but the pairing across rows is wrong.
    gold = [["a", 1], ["b", 2]]
    pred = [["a", 2], ["b", 1]]
    assert not results_match(gold, pred)[0]


def test_empty_results():
    assert results_match([], [])[0]
