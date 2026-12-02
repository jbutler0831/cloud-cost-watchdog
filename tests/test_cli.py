from cost_watchdog.cli import main


def test_scan_writes_report(ec2, tmp_path, capsys):
    ec2.create_volume(AvailabilityZone="us-east-1a", Size=100, VolumeType="gp2")
    out = tmp_path / "report.html"

    code = main(["scan", "--region", "us-east-1", "--output", str(out)])

    assert code == 0
    assert "$10.00" in out.read_text()
    assert "1 finding(s)" in capsys.readouterr().out


def test_missing_credentials_exit_2_with_hint(monkeypatch, tmp_path, capsys):
    for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SECURITY_TOKEN", "AWS_SESSION_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "none"))

    code = main(["scan", "--output", str(tmp_path / "r.html")])

    assert code == 2
    assert "aws configure" in capsys.readouterr().err


def test_min_cost_flag(ec2, tmp_path):
    ec2.create_volume(AvailabilityZone="us-east-1a", Size=100, VolumeType="gp2")  # $10.00
    ec2.create_volume(AvailabilityZone="us-east-1a", Size=5, VolumeType="gp2")  # $0.50
    default, raised = tmp_path / "default.html", tmp_path / "raised.html"

    assert main(["scan", "--output", str(default)]) == 0
    assert main(["scan", "--output", str(raised), "--min-cost", "20"]) == 0

    assert "1 small finding under $1.00 hidden" in default.read_text()
    assert "2 small findings under $20.00 hidden" in raised.read_text()


def test_negative_min_cost_rejected(capsys):
    import pytest
    with pytest.raises(SystemExit) as exc:
        main(["scan", "--min-cost", "-1"])
    assert exc.value.code == 2
    assert "--min-cost must be 0 or more" in capsys.readouterr().err


ROLE = "arn:aws:iam::111122223333:role/CloudCostWatchdogAudit"


def test_scan_via_assumed_role(tmp_path, capsys):
    import boto3
    boto3.setup_default_session()
    calls = []
    boto3.DEFAULT_SESSION.events.register("provide-client-params.sts.AssumeRole", lambda params, **kw: calls.append(dict(params)))
    out = tmp_path / "r.html"

    code = main(["scan", "--role-arn", ROLE, "--external-id", "acme-7f3a", "--output", str(out)])

    assert code == 0, capsys.readouterr().err
    assert calls == [{"RoleArn": ROLE, "RoleSessionName": "cloud-cost-watchdog", "ExternalId": "acme-7f3a", "DurationSeconds": 3600}]
    assert "Account 111122223333" in out.read_text()  # identity comes from the assumed role


def test_check_access_via_assumed_role(capsys):
    assert main(["check-access", "--role-arn", ROLE, "--external-id", "acme-7f3a"]) == 0


def test_role_arn_needs_external_id(capsys):
    import pytest
    with pytest.raises(SystemExit) as exc:
        main(["scan", "--role-arn", ROLE])
    assert exc.value.code == 2
    assert "--external-id is required" in capsys.readouterr().err


def test_bad_role_arn_rejected_before_any_call(capsys):
    import pytest
    with pytest.raises(SystemExit) as exc:
        main(["scan", "--role-arn", "arn:aws:iam::123:user/bob", "--external-id", "x"])
    assert exc.value.code == 2
    assert "--role-arn must look like" in capsys.readouterr().err


def test_branded_scan(ec2, tmp_path):
    out = tmp_path / "r.html"
    assert main(["scan", "--customer", "Demo Co", "--prepared-by", "Jor-EL", "--output", str(out)]) == 0
    html = out.read_text()
    assert "<title>AWS cost audit: Demo Co</title>" in html
    assert "<h1>AWS cost audit: Demo Co</h1>" in html
    assert "Prepared by <strong>Jor-EL</strong>" in html
