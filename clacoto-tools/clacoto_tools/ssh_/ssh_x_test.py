"""`ssh_x` tests: what goes into the ssh argv. The network is untouched — `subprocess.run` is replaced."""
import subprocess

from clacoto_tools.ssh_ import ssh_x as mod


def test_forwardings_are_cleared(monkeypatch):
    """An alias with `LocalForward` on a busy port did not execute the script at all."""
    seen = {}

    def _run(argv, **kwargs):
        seen['argv'] = argv

        return subprocess.CompletedProcess(argv, 0, 'ok\n', '')

    monkeypatch.setattr(mod.subprocess, 'run', _run)

    got = mod.ssh_x('-p 2222 prod', 'echo ok')

    assert got['code'] == 0
    assert seen['argv'][:3] == ['ssh', '-o', 'ClearAllForwardings=yes']
    assert seen['argv'][3:6] == ['-p', '2222', 'prod']
