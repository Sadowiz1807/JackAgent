from tools.run_demo import main


def test_demo_end_to_end(tmp_path):
    exit_code = main(["--workdir", str(tmp_path / "demo")])
    assert exit_code == 0
