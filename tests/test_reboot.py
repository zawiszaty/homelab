import importlib.machinery
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

reboot = importlib.machinery.SourceFileLoader(
    'reboot', str(Path(__file__).resolve().parents[1] / 'ansible/files/homelab-reboot')
).load_module()


class RebootTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.required = root / 'required'
        self.required.touch()
        self.state = root / 'pending'
        self.run = Mock()
        self.check = Mock(return_value='')
        self.notify = Mock()
        self.window = Mock(return_value=True)
        for mock in (patch.multiple(reboot, REQUIRED=self.required, STATE=self.state,
                                    run=self.run, check=self.check, notify=self.notify,
                                    in_window=self.window), patch.object(reboot.time, 'sleep')):
            mock.start()
            self.addCleanup(mock.stop)

    def test_not_required(self):
        self.required.unlink()
        reboot.plan()
        self.run.assert_not_called()

    def test_missed_window(self):
        self.window.return_value = False
        reboot.plan()
        self.run.assert_not_called()

    def test_busy_or_failed_health(self):
        for reason in ('backup', 'apt-daily', 'NAS 8096/health'):
            self.check.return_value = reason
            reboot.plan()
        self.run.assert_not_called()

    def test_backup_started_during_notice(self):
        self.check.side_effect = ['', 'backup']
        reboot.plan()
        self.run.assert_not_called()

    def test_slack_unavailable(self):
        self.notify.side_effect = RuntimeError
        with self.assertRaises(RuntimeError):
            reboot.plan()
        self.run.assert_not_called()

    def test_once_then_verify_on_new_boot(self):
        reboot.plan()
        reboot.plan()
        reboot.verify()
        self.run.assert_called_once_with('systemctl','--no-block','reboot')
        self.assertTrue(self.state.exists())
        with patch.object(reboot, 'BOOT', 'next'):
            reboot.verify()
        self.assertFalse(self.state.exists())
