"""Phone numbers are told apart from the other numbers on pages."""
from panoptes import phones
from panoptes.sources.sitereader import phones as page_phones


def test_product_codes_order_numbers_and_dates_are_not_phones():
    text = ("SKU: 4006381333931 · Item # 5551234567 · Order no. 20231187 · Model 7203-1188 · ISBN 9780306406157 "
            "Price 1 299 000 kr · Posted 2023-11-08 · 1234567 views · part/55512345 · AB-8616000")
    assert phones.find(text, "US") == [] and page_phones("", text) == set()


def test_labelled_and_linked_numbers_are_phones():
    text = "Contact us. Phone: +354 551 2342 · Mobile: (415) 555-2671 · Sími: 861 6000"
    assert {"+3545512342", "+14155552671", "8616000"} <= page_phones('<a href="tel:+1 415 555 2671">call</a>', text, "IS")
    assert phones.find("tel: +44 20 7946 0958", None) == ["+44 20 7946 0958"]


def test_a_barcode_is_not_a_phone_even_unlabelled():
    assert not phones.plausible("4006381333931")              # a valid EAN-13
    assert not phones.plausible("1234567", region="US") and not phones.plausible("0000000", region="IS")


def test_a_search_for_a_number_counts_only_the_number_on_its_own():
    assert phones.mentions("Call (415) 555-2671 for more", "+1 415 555 2671", None)
    assert phones.mentions("Ring +354 861 6000 today", "861 6000", "IS")
    assert not phones.mentions("SKU 9861600012 in stock", "861 6000", "IS")
    assert not phones.mentions("https://shop.example/product/8616000", "861 6000", "IS")
    assert not phones.mentions("Order #8616000 shipped", "861 6000", "IS")


def test_a_number_without_a_country_code_is_placed_in_a_country_where_it_exists():
    assert phones.region_for("861 6000", [None, "US", "IS"]) == "IS"
    assert phones.region_for("861 6000", ["US"]) is None
    assert phones.region_for("+354 861 6000", ["US"]) is None
