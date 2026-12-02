from cost_watchdog import pricing


def test_gp2_100gb_costs_10_dollars():
    assert pricing.volume_monthly(100, "gp2") == 10.00


def test_unknown_type_falls_back_to_gp2():
    assert pricing.volume_monthly(100, "brand-new-type") == 10.00


def test_eip_costs_3_60_per_month():
    assert pricing.eip_monthly() == 3.60


def test_snapshot_price():
    assert pricing.snapshot_monthly(200) == 10.00
