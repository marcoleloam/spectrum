"""Review and dream handoff integration; all T3 data is local fixture data."""
import contextlib
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_spectrum_handoff import VALID
from test_factory_dream import fd, make_state_db, PID

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'bin'))
import _handoff as H
import _review as R

TID = 'mcp:11111111-2222-3333-4444-555555555555'
TEXT = VALID.replace('+++\n', '+++\nthread_id = "' + TID + '"\n', 1)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        self.path = self.repo / '.factory/handoffs' / H.filename(TID)
        self.path.parent.mkdir(parents=True)
        self.thread = {'threadId': TID, 'projectId': PID, 'worktreePath': None}

    def review(self):
        return R.review(TID, show=lambda _: self.thread, resolve=lambda _: [self.repo])

    def test_raw_id_and_reversible_filename(self):
        from urllib.parse import unquote
        self.assertEqual(unquote(H.filename(TID)[:-3]), TID)
        self.assertNotEqual(H.filename('mcp:abc'), H.filename('mcp_abc'))
        self.assertEqual(H.validate(TEXT), [])
        with self.assertRaises(ValueError):
            H.filename('../escape')

    def test_auto_path_cli(self):
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'bin/spectrum'), 'handoff', 'new', '--thread-id', TID], cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('thread_id = "' + TID + '"', self.path.read_text())

    def test_valid_review(self):
        self.path.write_text(TEXT)
        result = self.review()
        self.assertTrue(result['ok'])
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(result['next_owner'], '[VERIFIED] Marco')
        self.assertTrue(result['claims'])
        self.assertTrue(result['evidence'])

    def test_missing_review(self):
        result = self.review()
        self.assertEqual(result['error'], 'no_handoff')
        self.assertIn('transcript', result['hint'])

    def test_invalid_and_wrong_identity(self):
        for text in (TEXT.replace('"complete"', '"invalid"'), TEXT.replace(TID, 'mcp:another')):
            self.path.write_text(text)
            result = self.review()
            self.assertFalse(result['ok'])
            self.assertEqual(result['error'], 'invalid_handoff')
            self.assertTrue(result['errors'])

    def test_worktree_precedence(self):
        worktree = self.repo / 'worktree'
        path = worktree / '.factory/handoffs' / H.filename(TID)
        path.parent.mkdir(parents=True)
        path.write_text(TEXT.replace('"complete"', '"partial"'))
        self.path.write_text(TEXT)
        self.thread['worktreePath'] = str(worktree)
        self.assertEqual(self.review()['status'], 'partial')

    def test_manifests_and_sqlite_resolution(self):
        folder = self.repo / 'projects'
        folder.mkdir()
        (folder / 'demo.toml').write_text(f't3_project_id = "{PID}"\nrepo_path = "{self.repo}"\n')
        self.assertEqual(R.project_roots(PID, [folder], self.repo / 'missing'), [self.repo])
        db = self.repo / 'state.sqlite'
        with contextlib.closing(sqlite3.connect(db)) as conn:
            conn.execute('CREATE TABLE projection_projects(project_id TEXT, workspace_root TEXT, deleted_at TEXT)')
            conn.execute('INSERT INTO projection_projects VALUES (?, ?, NULL)', (PID, str(self.repo)))
            conn.commit()
        self.assertEqual(R.project_roots(PID, [], db), [self.repo])
        self.assertEqual(R.project_roots('other', [], db), [])

    def test_cli_json_exit_codes(self):
        for result in ({'ok': True}, {'ok': False, 'error': 'no_handoff'}):
            with patch.object(R, 'review', return_value=result), contextlib.redirect_stdout(io.StringIO()) as out:
                code = R.main([TID, '--json'])
            self.assertEqual(code, 0 if result['ok'] else 1)
            self.assertEqual(json.loads(out.getvalue()), result)

    def test_t3_invocation_is_metadata_only(self):
        with patch.object(R.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, json.dumps({'thread': self.thread}))) as run:
            self.assertEqual(R.t3_show(TID), self.thread)
            self.assertEqual(run.call_args.args[0], ['t3', 'thread', 'show', TID, '--json', '--messages', '0'])

    def test_resolution_failure(self):
        def fail(_):
            raise subprocess.TimeoutExpired('t3', 30)
        self.assertEqual(R.review(TID, show=fail)['error'], 'thread_resolution_failed')
        self.assertEqual(R.review(TID, show=lambda _: self.thread, resolve=lambda _: [])['error'], 'repo_not_found')

    def export(self, worktree=None):
        db = self.repo / 'dream.sqlite'
        make_state_db(db, [{'id': TID, 'ended': '2026-11-15T00:00:00Z', 'messages': [('2026-11-15T00:00:00Z', 'TRANSCRIPT_ONLY')]}])
        if worktree:
            with contextlib.closing(sqlite3.connect(db)) as conn:
                conn.execute('UPDATE orchestration_v2_projection_threads SET payload_json=?', (json.dumps({'worktreePath': str(worktree)}),))
                conn.commit()
        with patch.object(fd, 'T3_STATE', db):
            threads, _ = fd.list_finished_threads(PID, None, {})
            exported, _, _ = fd.export_transcripts(PID, self.repo / 'out', threads, 1, [self.repo])
        entry = exported[0]
        return entry, (self.repo / 'out' / entry['file']).read_text()

    def test_dream_prefers_handoff_and_keeps_cursor(self):
        self.path.write_text(TEXT)
        entry, text = self.export()
        self.assertEqual(entry['source_kind'], 'handoff')
        self.assertNotIn('TRANSCRIPT_ONLY', text)
        self.assertIn('[VERIFIED]', text)
        self.assertEqual(entry['cursor_to']['last_message_id'], 'm000')
        self.assertEqual(entry['messages_written'], 0)

    def test_dream_prefers_thread_worktree(self):
        worktree = self.repo / 'worktree'
        path = worktree / '.factory/handoffs' / H.filename(TID)
        path.parent.mkdir(parents=True)
        path.write_text(TEXT.replace('Contract implemented', 'WORKTREE_HANDOFF'))
        entry, text = self.export(worktree)
        self.assertEqual(entry['handoff_path'], str(path))
        self.assertIn('WORKTREE_HANDOFF', text)

    def test_dream_missing_falls_back(self):
        entry, text = self.export()
        self.assertEqual(entry['source_kind'], 'transcript')
        self.assertIn('TRANSCRIPT_ONLY', text)

    def test_dream_invalid_falls_back_with_errors(self):
        self.path.write_text(TEXT.replace('"complete"', '"done"'))
        entry, text = self.export()
        self.assertEqual(entry['source_kind'], 'transcript')
        self.assertTrue(entry['handoff_errors'])
        self.assertIn('TRANSCRIPT_ONLY', text)


if __name__ == '__main__':
    unittest.main()
