"""Notify regression tests using only the standard library."""
import contextlib
import hashlib
import hmac
import threading
import io
import json
import os
from pathlib import Path
import plistlib
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bin'))
import _notify as n


def row(status='running', pending=0, run_id='run-1', request_ids=None):
    return dict(thread_id='thread', project_id='project', project_title='Project',
                thread_title='Task', status=status, pendingRequestCount=pending, run_id=run_id,
                pending_request_ids=request_ids if request_ids is not None else [f'q-{i}' for i in range(pending)])


class NotifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'state.json'
        self.send = Mock(return_value=True)

    def cycle(self, rows, credentials=('https://example.invalid', 'fixture'), timestamp=0):
        return n.cycle(self.path, rows, credentials, self.send, timestamp)

    def test_transitions_restart_and_idempotence(self):
        self.cycle([row()])
        self.assertEqual(self.send.call_count, 0)
        for status in ('completed', 'failed', 'error'):
            self.cycle([row(status)])
            self.cycle([row(status)])
        self.cycle([row(pending=1)])
        self.cycle([row(pending=2)])
        self.assertEqual(self.send.call_count, 5)
        # Every cycle reloads persisted state, as a restarted watcher would.
        self.cycle([row()])
        self.cycle([row('completed')])
        self.assertEqual(self.send.call_count, 5)
        event = self.send.call_args.args[0]
        self.assertEqual(set(event), {'thread_id','project_id','project_title','thread_title','state','at'})

    def test_new_request_on_pending_thread_and_restart(self):
        self.cycle([row()])
        self.cycle([row(request_ids=['a'])])
        first = self.send.call_args.args[2]
        self.cycle([row(request_ids=['b', 'a'])])
        second = self.send.call_args.args[2]
        self.assertNotEqual(first, second)
        self.assertEqual(self.send.call_count, 2)
        self.cycle([row(request_ids=['a', 'b'])])
        self.cycle([row(request_ids=['b'])])
        self.cycle([row(request_ids=['a'])])
        self.assertEqual(self.send.call_count, 2)

    def test_second_run_end_notifies_without_intermediate_running_snapshot(self):
        for status in ('completed', 'failed', 'error'):
            with self.subTest(status=status):
                self.path.unlink(missing_ok=True)
                self.send.reset_mock()
                self.cycle([row()])
                self.cycle([row(status, run_id='first')])
                first = self.send.call_args.args[2]
                self.cycle([row(status, run_id='second')])
                self.assertNotEqual(first, self.send.call_args.args[2])
                self.cycle([row(status, run_id='second')])
                self.assertEqual(self.send.call_count, 2)

    def test_baseline_ids_do_not_reappear_as_new_events(self):
        self.cycle([row('completed', request_ids=['a'])])
        self.cycle([row()])
        self.cycle([row('completed', request_ids=['a'])])
        self.send.assert_not_called()
        self.cycle([row('completed', request_ids=['a', 'b'])])
        self.send.assert_called_once()

    def test_retry_identity_survives_restart_and_new_event(self):
        self.cycle([row()])
        self.send.return_value = False
        self.cycle([row(request_ids=['a'])])
        first = self.send.call_args.args
        self.cycle([row(request_ids=['a', 'b'])], timestamp=1)
        second = self.send.call_args.args
        self.assertNotEqual(first[2], second[2])
        self.send.return_value = True
        self.cycle([row(request_ids=['a', 'b'])], timestamp=60)
        self.assertEqual(self.send.call_args.args, first)
        self.cycle([row(request_ids=['a', 'b'])], timestamp=61)
        self.assertEqual(self.send.call_args.args, second)
        self.assertEqual(len(n.read_state(self.path)['sent']), 2)

    def test_legacy_migration_preserves_backoff_and_baselines_known_threads(self):
        identity = json.dumps(['thread', 'pending'], separators=(',', ':'))
        event = {k: row()[k] for k in ('thread_id', 'project_id', 'project_title', 'thread_title')}
        event.update(state='pending', at='original')
        n.save_state(self.path, dict(version=1, observed={'thread': ['pending']}, sent=[],
                                    pending={identity: dict(event=event, attempts=2, next_attempt=120)}))
        self.cycle([row(request_ids=['a'])], timestamp=119)
        self.send.assert_not_called()
        self.cycle([row(request_ids=['a'])], timestamp=120)
        self.assertEqual(self.send.call_args.args[2], identity)
        self.cycle([row(request_ids=['a', 'b'])], timestamp=121)
        self.assertEqual(self.send.call_count, 2)
        self.assertNotEqual(self.send.call_args.args[2], identity)

    def test_http_idempotency_uses_event_identity_only(self):
        opener = Mock()
        opener.open.return_value.__enter__ = Mock(return_value=Mock(status=200))
        opener.open.return_value.__exit__ = Mock(return_value=False)
        event = dict(thread_id='t', project_id='p', project_title='Project',
                     thread_title='Thread', state='pending', at='2026-11-17T12:00:00+00:00')
        keys = []
        with patch.object(n.urllib.request, 'build_opener', return_value=opener):
            for identity in ('request-a', 'request-a', 'request-b', 'run-a', 'run-b'):
                self.assertTrue(n.post(event, ('https://example.invalid', 'fixture'), identity))
                request = opener.open.call_args.args[0]
                keys.append(request.get_header('X-openbot-delivery-id'))
                self.assertEqual(json.loads(request.data),
                                 dict(type='spectrum.t3.thread', occurredAt=event['at'], data=event))
        self.assertEqual(keys[0], keys[1])
        self.assertEqual(len(set(keys)), 4)

    def test_baseline_and_missing_credentials(self):
        self.cycle([row('completed')], None)
        self.cycle([row()], None)
        state = self.cycle([row('failed')], None)
        self.assertEqual(len(state['pending']), 1)
        self.send.assert_not_called()
        self.cycle([row('failed')])
        self.send.assert_called_once()

    def test_backoff_and_filtered_queue(self):
        self.cycle([row()])
        self.send.return_value = False
        self.cycle([row('completed')])
        self.cycle([row('completed')], timestamp=59)
        self.assertEqual(self.send.call_count, 1)
        self.cycle([row('completed')], timestamp=60)
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(self.cycle([])['pending'], {})

    def test_new_thread_after_baseline(self):
        self.cycle([])
        self.cycle([row('completed')])
        self.send.assert_called_once()

    def test_corrupt_state_fails_closed(self):
        self.path.write_text('{')
        with self.assertRaises(ValueError):
            self.cycle([row('completed')])
        self.send.assert_not_called()

    def test_read_only_snapshot_and_exclusions(self):
        db = Path(self.tmp.name) / 't3.sqlite'
        with sqlite3.connect(db) as c:
            c.executescript('''
              CREATE TABLE projection_projects(project_id,title,archived_at,deleted_at);
              CREATE TABLE orchestration_v2_projection_threads(thread_id,project_id,title,payload_json,archived_at,deleted_at);
              CREATE TABLE orchestration_v2_projection_runs(thread_id,ordinal,status,run_id);
              CREATE TABLE orchestration_v2_projection_runtime_requests(thread_id,status,runtime_request_id);
              INSERT INTO projection_projects VALUES ('p','Project',NULL,NULL);
            ''')
            for tid, title, payload, archived in [
                ('ok','Task',{},None), ('self','Task',{},None),
                ('watch','Any watcher',{},None), ('notify','Spectrum notify',{},None),
                ('settled','Task',{'settledOverride':'settled'},None),
                ('settled_at','Task',{'settledAt':'2026-01-01'},None),
                ('archive','Task',{},'2026-01-01')]:
                c.execute('INSERT INTO orchestration_v2_projection_threads VALUES (?, ?, ?, ?, ?, NULL)',
                          (tid,'p',title,json.dumps(payload),archived))
            c.execute("INSERT INTO orchestration_v2_projection_runs VALUES ('ok',1,'failed','r-1')")
            c.execute("INSERT INTO orchestration_v2_projection_runs VALUES ('ok',2,'completed','r-2')")
            c.execute("INSERT INTO orchestration_v2_projection_runtime_requests VALUES ('ok','pending','q-1')")
        c.close()
        before = db.read_bytes()
        with patch.dict(os.environ, {'SPECTRUM_NOTIFY_IGNORE_THREADS':'self'}):
            rows = n.snapshot(db)
        self.assertEqual([r['thread_id'] for r in rows], ['ok'])
        self.assertEqual([json.loads(k) for k in n.states(rows[0])],
                         [['ok', 'completed', 'run', 'r-2'], ['ok', 'pending', 'request', 'q-1']])
        self.assertEqual(db.read_bytes(), before)

    def test_keychain_existence_never_requests_value(self):
        with patch.object(n.subprocess, 'run', return_value=Mock(returncode=0)) as run:
            self.assertTrue(n.keychain())
            self.assertNotIn('-w', run.call_args.args[0])
        with patch.object(n.subprocess, 'run', return_value=Mock(returncode=44)):
            self.assertIsNone(n.keychain(True))

    def test_transport_sanitizes_errors_and_blocks_redirects(self):
        opener = Mock()
        opener.open.side_effect = ValueError('sensitive transport details')
        with patch.object(n.urllib.request, 'build_opener', return_value=opener):
            with self.assertLogs(n.LOG) as logs:
                self.assertFalse(n.post(dict(thread_id='t', project_id='p', project_title='Project',
                                             thread_title='Thread', state='completed', at='2026-11-17T12:00:00+00:00'), ('https://example.invalid', 'fixture'), 'event-identity'))
        self.assertNotIn('sensitive transport details', ''.join(logs.output))
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_method(), 'POST')
        self.assertTrue(request.get_header('X-openbot-signature').startswith('sha256='))
        self.assertTrue(request.get_header('X-openbot-delivery-id'))
        self.assertIsNone(n.NoRedirect().redirect_request(None,None,302,'',{},'https://example.invalid'))

    def test_install_uninstall_and_status(self):
        folder = Path(self.tmp.name)
        with patch.object(n, 'RUN', folder), patch.object(n, 'PLIST', folder/'agent.plist'), \
             patch.object(n, 'setup'), patch.object(n, 'loaded', return_value=False), \
             patch.object(n, 'launchctl', return_value=0) as launch, \
             patch.object(n, 'keychain', return_value=False), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(n.main(['install']), 0)
            config = plistlib.loads((folder/'agent.plist').read_bytes())
            self.assertTrue(config['KeepAlive'] and config['RunAtLoad'])
            self.assertEqual(config['ProgramArguments'], [str(n.BINARY),'notify','watch'])
            self.assertEqual(n.main(['status']), 0)
            for target in n.TARGETS:
                self.assertIn(f'{target} Keychain item exists: no', output.getvalue())
                self.assertIn(f'{target} Events pending: 0', output.getvalue())
            ignored = config['EnvironmentVariables']['SPECTRUM_NOTIFY_IGNORE_THREADS']
            self.assertIn('20517ce6-e7c5-435c-bcbd-c49e4ecb8f28', ignored)
            self.assertIn('01a1d617-e6dd-7141-a13d-5a022ec27a44', ignored)
            self.assertEqual(n.main(['uninstall']), 0)
            self.assertFalse((folder/'agent.plist').exists())

    def test_test_event_and_no_credentials(self):
        with patch.object(n, 'setup'), patch.object(n, 'keychain', return_value=None), \
             patch.object(n, 'deliver') as send, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(n.main(['test']), 1)
            send.assert_not_called()
        with patch.object(n, 'setup'), patch.object(n, 'keychain', return_value=('url','fixture')), \
             patch.object(n, 'deliver', return_value=202) as send, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(n.main(['test']), 0)
            self.assertEqual(send.call_args.args[0]['state'], 'test')
            self.assertEqual(send.call_count, 2)

    def test_dual_independent_backoff_dedupe_and_timeout(self):
        for failing in n.TARGETS:
            with self.subTest(failing=failing), tempfile.TemporaryDirectory() as folder:
                other = next(t for t in n.TARGETS if t != failing)
                delivered = threading.Event()
                def transport(event, creds, identity, target):
                    if target == failing:
                        self.assertTrue(delivered.wait(2), 'other delivery blocked by timeout')
                        return None
                    delivered.set()
                    return 202
                with patch.object(n, 'RUN', Path(folder)), patch.object(n, 'enabled_targets', return_value=list(n.TARGETS)), \
                     patch.object(n, 'keychain', return_value=('https://example.invalid', 'secret')), \
                     patch.object(n, 'deliver', side_effect=transport) as send:
                    n.dual_cycle([row()])
                    n.dual_cycle([row('completed')])
                    failed = n.read_state(n.target_path(failing))
                    good = n.read_state(n.target_path(other))
                    self.assertEqual(len(failed['pending']), 1)
                    self.assertEqual(len(good['sent']), 1)
                    self.assertEqual(good['pending'], {})
                    n.dual_cycle([row('completed')])
                    self.assertEqual(send.call_count, 2)
                    self.assertEqual(n.read_state(n.target_path(other)), good | {'last_cycle': n.read_state(n.target_path(other))['last_cycle']})

    def test_corrupt_target_does_not_block_other(self):
        with patch.object(n, 'RUN', Path(self.tmp.name)), patch.object(n, 'enabled_targets', return_value=list(n.TARGETS)), \
             patch.object(n, 'keychain', return_value=('url', 'secret')), patch.object(n, 'deliver', return_value=202) as send:
            n.dual_cycle([row()])
            n.target_path('grokbot').write_text('{')
            n.dual_cycle([row('completed')])
            self.assertEqual(send.call_count, 1)
            self.assertEqual(send.call_args.args[3], 'openbot')
            self.assertEqual(len(n.read_state(n.target_path('openbot'))['sent']), 1)

    def test_upgrade_and_newly_enabled_target_baseline(self):
        with patch.object(n, 'RUN', Path(self.tmp.name)), patch.object(n, 'enabled_targets', return_value=['openbot']) as enabled, \
             patch.object(n, 'keychain', return_value=('https://example.invalid', 'secret')), \
             patch.object(n, 'deliver', return_value=202) as send:
            n.cycle(n.target_path('openbot'), [row()], None)
            n.cycle(n.target_path('openbot'), [row('completed')], ('url', 'secret'), lambda *a: True)
            enabled.return_value = list(n.TARGETS)
            n.dual_cycle([row('completed')])
            send.assert_not_called()
            n.dual_cycle([row('failed', run_id='new')])
            self.assertEqual(send.call_count, 2)
            enabled.return_value = ['openbot']
            n.dual_cycle([row('error', run_id='disabled')])
            enabled.return_value = list(n.TARGETS)
            send.reset_mock()
            n.dual_cycle([row('error', run_id='disabled')])
            send.assert_not_called()

    def test_wire_contracts_and_success_codes(self):
        event = dict(thread_id='t', project_id='p', project_title='Project',
                     thread_title='Thread', state='test', at='original')
        creds = ('https://example.invalid', 'fixture-secret')
        grok = n.grok_request(event, creds, 'identity')
        self.assertEqual(json.loads(grok.data), event)
        self.assertEqual(grok.get_header('Authorization'), 'Bearer fixture-secret')
        self.assertEqual(grok.get_header('Idempotency-key'), hashlib.sha256(b'identity').hexdigest())
        self.assertIsNone(grok.get_header('X-openbot-signature'))
        with patch.object(n.time, 'time', return_value=123):
            request = n.signed_request(event, creds, 'identity')
        expected = hmac.new(b'fixture-secret', b'123.' + hashlib.sha256(b'identity').hexdigest().encode() + b'.' + request.data, hashlib.sha256).hexdigest()
        self.assertEqual(request.get_header('X-openbot-signature'), 'sha256=' + expected)
        self.assertIsNone(request.get_header('Authorization'))
        for status in (199, 200, 201, 202, 204, 299, 300, 503):
            self.assertEqual(n.accepted('grokbot', status), 200 <= status < 300)
            self.assertEqual(n.accepted('openbot', status), status in (200, 202))

    def test_config_and_invalid_credentials_are_isolated(self):
        home = Path(self.tmp.name)
        (home / 'config').mkdir()
        with patch.object(n, 'HOME', home):
            self.assertEqual(n.enabled_targets(), list(n.TARGETS))
            (home / 'config/notify.json').write_text('{"enabled_targets":["grokbot"]}')
            self.assertEqual(n.enabled_targets(), ['grokbot'])
        for value in (b'http://example.invalid secret', b'https://user:pass@example.invalid secret', b'https://example.invalid two secrets'):
            with patch.object(n.subprocess, 'run', return_value=Mock(returncode=0, stdout=value)):
                self.assertIsNone(n.keychain(True, 'grokbot'))
        with patch.object(n, 'setup'), patch.object(n, 'keychain', side_effect=lambda value, target: None if target == 'grokbot' else ('url', 'secret')), \
             patch.object(n, 'deliver', return_value=202) as send, contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(n.main(['test']), 1)
            self.assertIn('grokbot: not sent', output.getvalue())
            self.assertIn('openbot: HTTP 202', output.getvalue())
            send.assert_called_once()
            self.assertNotIn('secret', output.getvalue())

    def test_test_status_output_and_fresh_identity(self):
        with patch.object(n, 'setup'), patch.object(n, 'keychain', return_value=('https://private.invalid', 'private-secret')), \
             patch.object(n, 'deliver', side_effect=lambda e, c, i, t: 204 if t == 'grokbot' else 202) as send, \
             contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(n.main(['test']), 0)
            first = send.call_args.args[2]
            self.assertEqual(n.main(['test']), 0)
            self.assertNotEqual(first, send.call_args.args[2])
            self.assertIn('grokbot: HTTP 204', output.getvalue())
            self.assertIn('openbot: HTTP 202', output.getvalue())
            self.assertNotIn('private', output.getvalue())
        for target in n.TARGETS:
            opener = Mock()
            opener.open.side_effect = RuntimeError('https://private.invalid private-secret response-body signature')
            with patch.object(n.urllib.request, 'build_opener', return_value=opener), self.assertLogs(n.LOG) as logs:
                self.assertIsNone(n.deliver({}, ('url', 'private-secret'), 'id', target))
            self.assertNotIn('private', ''.join(logs.output))
            self.assertNotIn('response-body', ''.join(logs.output))


if __name__ == '__main__':
    unittest.main()
