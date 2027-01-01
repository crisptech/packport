import pytest

from packport.__main__ import main


@pytest.mark.parametrize("args", [
    ["--list", "a.zip", "--extract", "a.zip", "out"],
    ["--list", "a.zip", "stray"],
    ["--extract", "a.zip", "out", "extra"],
    ["--list", "a.zip", "--max-size", "none"],
    ["a.txt", "a.zip", "--max-size", "free"],
    ["a.txt", "a.zip", "--encoding", "cp932"],
])


def test_reject_unused_arguments(args, capsys):
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    assert "error:" in capsys.readouterr().err
