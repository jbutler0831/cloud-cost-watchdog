from cost_watchdog import pricing


def test_gp2_100gb_costs_10_dollars():
    assert pricing.volume_monthly(100, "gp2") == 10.00


def test_unknown_type_falls_back_to_gp2():
    assert pricing.volume_monthly(100, "brand-new-type") == 10.00


def test_eip_costs_3_60_per_month():
    assert pricing.eip_monthly() == 3.60


def test_snapshot_price():
    assert pricing.snapshot_monthly(200) == 10.00


def test_gp3_savings_include_matching_performance():
    assert pricing.gp3_savings(100) == 2.00
    assert pricing.gp3_savings(1000) == 15.00
    assert pricing.gp3_savings(5000) == 35.00  # 100 - 60 for 12000 extra IOPS - 5 throughput


def test_lb_and_nat_monthly():
    assert pricing.lb_monthly() == 16.20
    assert pricing.nat_monthly() == 32.40


def test_rds_pricing():
    assert pricing.rds_instance_monthly("db.t3.micro", multi_az=False) == 12.24
    assert pricing.rds_instance_monthly("db.t3.micro", multi_az=True) == 24.48
    assert pricing.rds_instance_monthly("db.unknown", multi_az=False) is None
    assert pricing.rds_storage_monthly(20) == 2.30


def test_logs_pricing():
    assert pricing.logs_monthly(10e9) == 0.30
