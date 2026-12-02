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
