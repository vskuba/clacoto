import subprocess
import sys

from calc import add


def test_add():
    assert add(1, 2) == 3


def test_child_bonus_runs_in_a_child_process():
    out = subprocess.run(
        [sys.executable, "-c", "import calc; print(calc.child_bonus(2))"],
        capture_output=True, text=True)
    assert out.stdout.strip() == "4"
