"""Offline tests for local registry configuration and generated dev box setup commands."""
import importlib.util
import os
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
FEED = 'https://packages.example.com/npm'


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class NpmRegistry(unittest.TestCase):
    def setUp(self):
        self.check = load_script('check-setup')
        self.check.WS = {'npm_feed': ''}

    def test_existing_registry_is_probed_when_no_shared_feed_is_set(self):
        with mock.patch.object(self.check.L, 'which', return_value='npm'), \
                mock.patch.object(self.check, 'tool_version', return_value=(0, '11.0.0')), \
                mock.patch.object(self.check.L, 'run', return_value=(0, FEED, '')), \
                mock.patch.object(self.check.L, 'node_reachable', side_effect=[False, True]) as reachable:
            result = self.check.check_npm(False)
        self.assertTrue(result['ok'])
        self.assertTrue(result['uses_feed'])
        self.assertTrue(result['blocked'])
        reachable.assert_any_call(FEED + '/yarn')

    def test_unreachable_configured_registry_is_reported_even_if_public_answers(self):
        for public_reachable in (False, True):
            with self.subTest(public_reachable=public_reachable), \
                    mock.patch.object(self.check.L, 'which', return_value='npm'), \
                    mock.patch.object(self.check, 'tool_version', return_value=(0, '11.0.0')), \
                    mock.patch.object(self.check.L, 'run', return_value=(0, FEED, '')), \
                    mock.patch.object(self.check.L, 'node_reachable', side_effect=[public_reachable, False]):
                result = self.check.check_npm(False)
            self.assertFalse(result['ok'])
            self.assertIn("isn't reachable", result['detail'])

    def test_existing_http_registry_uses_its_configured_transport(self):
        requests = []

        class Registry(BaseHTTPRequestHandler):
            def do_HEAD(self):
                requests.append(self.path)
                self.send_response(404)
                self.end_headers()

            def log_message(self, *_):
                pass

        with HTTPServer(('127.0.0.1', 0), Registry) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                url = 'http://127.0.0.1:%s/yarn' % server.server_port
                self.assertTrue(self.check.L.node_reachable(url, timeout=2))
                self.assertEqual(requests, ['/yarn'])
            finally:
                server.shutdown()
                worker.join()

    def test_unreadable_registry_is_not_reported_as_ready(self):
        for reply in ((1, '', 'configuration error'), (0, '', '')):
            with self.subTest(reply=reply), \
                    mock.patch.object(self.check.L, 'which', return_value='npm'), \
                    mock.patch.object(self.check, 'tool_version', return_value=(0, '11.0.0')), \
                    mock.patch.object(self.check.L, 'run', return_value=reply):
                result = self.check.check_npm(True)
            self.assertFalse(result['ok'])
            self.assertIn('registry could not be read', result['detail'])
            self.assertIn('npm config get registry', result['fix'])

    def test_yarn_fix_does_not_set_an_empty_registry(self):
        with mock.patch.object(self.check.L, 'which', return_value=None):
            result = self.check.check_yarn({})
        self.assertNotIn('config set registry', result['fix'])
        self.assertIn('install -g yarn', result['fix'])

    def test_devbox_leaves_existing_registry_alone_by_default(self):
        with mock.patch.dict(os.environ, {'npm_config_registry': '', 'NPM_CONFIG_REGISTRY': ''}):
            devbox = load_script('devbox')
        self.assertNotIn('config set registry', devbox.USER_SETUP)
        self.assertIn('npm.cmd install -g yarn', devbox.USER_SETUP)

    def test_local_registry_override_reaches_checks_and_devbox_commands(self):
        feed = FEED + "/?label=O'Reilly"
        with mock.patch.dict(os.environ, {'npm_config_registry': feed, 'NPM_CONFIG_REGISTRY': feed}):
            check = load_script('check-setup')
            devbox = load_script('devbox')
        with mock.patch.object(check.L, 'which', return_value=None):
            result = check.check_yarn({})
        self.assertIn('config set registry "%s"' % feed, result['fix'])
        command = "npm.cmd config set registry '%s'" % feed.replace("'", "''")
        self.assertIn(command, devbox.USER_SETUP)
        self.assertIn(command, devbox.paste_script())


if __name__ == '__main__':
    unittest.main()
