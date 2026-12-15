from app.portfolio.service import AUTO_TAG, TAP_TAG, order_tag


def test_order_tag_separates_auto_trade():
    assert order_tag("paper:m:UP:auto:abc:s8") == AUTO_TAG
    assert order_tag("paper:m:UP:s8:sell:abc") == AUTO_TAG
    assert order_tag("paper:m:UP:tap:abc:s9") == TAP_TAG
    assert order_tag("paper:m:UP:s1") == ""
