import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "infrastructure/request-logs/deploy.py"
spec = importlib.util.spec_from_file_location("request_logs", SOURCE)
deployment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deployment)


class RolloutTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        root = self.folder / "request-logs"
        root.mkdir()
        (root / "request.cjs").write_text("test")
        self.override = self.folder / "docker-compose.override.yml"
        change = patch.object(deployment, "ROOT", root)
        change.start()
        self.addCleanup(change.stop)

    def test_existing_unmanaged_override_is_preserved(self):
        self.override.write_text('{"services": {}}')
        with self.assertRaisesRegex(RuntimeError, "unmanaged"):
            deployment.deploy("jellyseerr")
        self.assertEqual(self.override.read_text(), '{"services": {}}')

    def test_failure_restores_previous_services(self):
        old = json.dumps({deployment.MARK: True, "services": {"sonarr": {}}})
        self.override.write_text(old)
        info = {"Image": "sha", "Config": {"Image": "tag", "Env": []}}
        with patch.object(deployment, "state", return_value=info), \
             patch.object(deployment, "docker", return_value="sha") as docker, \
             patch.object(deployment, "verify", side_effect=[None, RuntimeError("no ID"), None]):
            with self.assertRaisesRegex(RuntimeError, "no ID"):
                deployment.deploy("jellyseerr")
        self.assertEqual(self.override.read_text(), old)
        self.assertEqual(sum("up" in c.args for c in docker.call_args_list), 2)


class NodeTests(unittest.TestCase):
    def test_only_valid_context_is_logged_without_request_data(self):
        import subprocess
        program = """
const http = require('node:http');
const server = http.createServer((req, res) => res.writeHead(204).end());
server.listen(0, '127.0.0.1', async () => {
    const url = 'http://127.0.0.1:' + server.address().port + '/sensitive?token=private';
    for (const id of ['0'.repeat(32), 'bad', '1'.repeat(32)]) {
        await fetch(url, {headers: {traceparent: '00-' + id + '-1234567812345678-01'}});
    }
    server.close();
    server.closeAllConnections();
});
"""
        result = subprocess.check_output(
            ["node", "--require", str(SOURCE.with_name("request.cjs")), "-e", program],
            text=True, timeout=10,
        )
        self.assertEqual(result.strip(), f"request_complete trace_id={'1'*32} status=204")
