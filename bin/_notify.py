"""Read-only T3 transition watcher and macOS LaunchAgent management."""
from __future__ import annotations

import argparse
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import datetime
import fcntl
import hashlib
import hmac
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import plistlib
import re
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import urllib.parse

LABEL = 'com.spectrum.notify'
SERVICE = 'Spectrum.Webhook.openbot'
ACCOUNT = 'spectrum'
TARGETS = {'grokbot': ('Spectrum.Webhook.grokbot', 'factory'),
           'openbot': (SERVICE, ACCOUNT)}
EVENT_TYPE = 'spectrum.t3.thread'
EVENT_FIELDS = ('thread_id', 'project_id', 'project_title', 'thread_title', 'state', 'at')
HOME = Path(os.environ.get('SPECTRUM_HOME') or os.environ.get('FACTORY_ROOT')
            or '~/.t3/spectrum').expanduser().absolute()
RUN = HOME / 'run'
PLIST = Path.home() / 'Library/LaunchAgents' / (LABEL + '.plist')
BINARY = HOME / 'bin/spectrum'
DATABASE = Path.home() / '.t3/userdata/statev2.sqlite'
LOG = logging.getLogger('spectrum.notify')


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def setup():
    RUN.mkdir(parents=True, exist_ok=True)
    if not LOG.handlers:
        handler = RotatingFileHandler(RUN / 'notify.log', maxBytes=1000000, backupCount=3)
        handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
        LOG.addHandler(handler)
        LOG.setLevel(logging.INFO)


def keychain(value=False, target="openbot"):
    """Capture all security output; never include it in diagnostics."""
    service, account = TARGETS[target]
    args = ['/usr/bin/security', 'find-generic-password', '-s', service, '-a', account]
    if value:
        args.append('-w')
    try:
        result = subprocess.run(args, capture_output=True, timeout=10)
        if not value:
            return result.returncode == 0
        if result.returncode:
            return None
        url, key = result.stdout.decode().strip().split(' ', 1)
        parsed = urllib.parse.urlsplit(url)
        parsed.port  # Validate malformed port numbers without exposing the URL.
        if any(c.isspace() for c in url) or parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or not key or any(c.isspace() for c in key):
            return None
        return url, key
    except (OSError, ValueError, UnicodeError, subprocess.TimeoutExpired):
        return None if value else False


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def signed_request(event, credentials, identity):
    """Serialize once: the signed bytes are exactly the bytes submitted to OpenBot."""
    url, signing_secret = credentials
    data = {field: event[field] for field in EVENT_FIELDS}
    body = json.dumps({'type': EVENT_TYPE, 'occurredAt': data['at'], 'data': data},
                      separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    timestamp = str(int(time.time()))
    delivery_id = hashlib.sha256(identity.encode('utf-8')).hexdigest()
    signed = timestamp.encode('ascii') + b'.' + delivery_id.encode('ascii') + b'.' + body
    signature = hmac.new(signing_secret.encode('utf-8'), signed, hashlib.sha256).hexdigest()
    return urllib.request.Request(url, data=body, method='POST', headers={
        'Content-Type': 'application/json',
        'x-openbot-timestamp': timestamp,
        'x-openbot-delivery-id': delivery_id,
        'x-openbot-signature': 'sha256=' + signature,
    })


def grok_request(event, credentials, identity):
    url, secret = credentials
    return urllib.request.Request(url, data=json.dumps(event).encode(), method='POST', headers={
        'Content-Type': 'application/json', 'Authorization': 'Bearer ' + secret,
        'Idempotency-Key': hashlib.sha256(identity.encode()).hexdigest(),
    })


def accepted(target, status):
    return status is not None and (200 <= status < 300 if target == 'grokbot' else status in (200, 202))


def deliver(event, credentials, identity, target='openbot'):
    """Return only a status code; never read response bodies or expose errors."""
    try:
        request = (grok_request if target == 'grokbot' else signed_request)(event, credentials, identity)
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=15) as response:
            return response.status
    except urllib.error.HTTPError as error:
        status = error.code
        error.close()
        return status
    except Exception:
        LOG.warning('%s delivery failed; details suppressed', target)
        return None


def post(event, credentials, identity):
    return accepted('openbot', deliver(event, credentials, identity))


def snapshot(database=DATABASE):
    """Select metadata only; never read message tables or complete payloads."""
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
        db.execute('PRAGMA query_only=ON')
        db.row_factory = sqlite3.Row
        rows = db.execute('''
            SELECT t.thread_id, t.project_id, t.title AS thread_title,
                   COALESCE(p.title, '') AS project_title,
                   json_extract(t.payload_json, '$.settledOverride') AS settled,
                   json_extract(t.payload_json, '$.settledAt') AS settled_at,
                   json_extract(t.payload_json, '$.unsettledAt') AS unsettled_at,
                   (SELECT r.status FROM orchestration_v2_projection_runs r
                    WHERE r.thread_id=t.thread_id ORDER BY r.ordinal DESC LIMIT 1) AS status,
                   (SELECT r.run_id FROM orchestration_v2_projection_runs r
                    WHERE r.thread_id=t.thread_id ORDER BY r.ordinal DESC LIMIT 1) AS run_id,
                   (SELECT json_group_array(q.runtime_request_id)
                    FROM orchestration_v2_projection_runtime_requests q
                    WHERE q.thread_id=t.thread_id AND q.status='pending') AS pending_request_ids,
                   (SELECT count(*) FROM orchestration_v2_projection_runtime_requests q
                    WHERE q.thread_id=t.thread_id AND q.status='pending') AS pendingRequestCount
            FROM orchestration_v2_projection_threads t
            LEFT JOIN projection_projects p ON p.project_id=t.project_id
            WHERE t.archived_at IS NULL AND t.deleted_at IS NULL
              AND p.archived_at IS NULL AND p.deleted_at IS NULL
        ''').fetchall()
    ignored = set(os.environ.get('SPECTRUM_NOTIFY_IGNORE_THREADS', '').split(','))
    ignored.update(os.environ.get(k, '') for k in ('T3CODE_THREAD_ID', 'CODEX_THREAD_ID'))
    result = []
    for row in rows:
        row = dict(row)
        row['pending_request_ids'] = json.loads(row['pending_request_ids'])
        if row['thread_id'] in ignored or re.search(r'\b(notify|watcher|watchdog)\b', row['thread_title'], re.I):
            continue
        if row['settled'] == 'settled' or (row['settled'] != 'active' and row['settled_at'] and
                (not row['unsettled_at'] or row['settled_at'] >= row['unsettled_at'])):
            continue
        result.append(row)
    return result


def read_state(path):
    if not path.exists():
        return {'version': 2, 'observed': {}, 'sent': [], 'pending': {}, 'last_cycle': None}
    data = json.loads(path.read_text())
    if (data.get('version') not in (1, 2) or not isinstance(data.get('observed'), dict)
            or not isinstance(data.get('sent'), list) or not isinstance(data.get('pending'), dict)):
        raise ValueError('Invalid state')
    return data


def save_state(path, state):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w') as stream:
        os.chmod(tmp, 0o600)
        json.dump(state, stream)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)


def states(row):
    """Return event identities, never a hash of the changing pending set."""
    result = []
    tid = row['thread_id']
    if row.get('status') in ('completed', 'failed', 'error'):
        result.append(json.dumps([tid, row['status'], 'run', row['run_id']], separators=(',', ':')))
    for request_id in sorted(set(row.get('pending_request_ids', []))):
        result.append(json.dumps([tid, 'pending', 'request', request_id], separators=(',', ':')))
    return result


def cycle(path, rows, credentials, send=post, timestamp=None, target="openbot"):
    initialized = path.exists()
    state = read_state(path)
    legacy = state['version'] == 1
    state['version'] = 2
    tick = time.time() if timestamp is None else timestamp
    eligible = {r['thread_id'] for r in rows}
    # Drop queued events for threads that became archived, settled or excluded.
    state['pending'] = {k: v for k, v in state['pending'].items() if v['event']['thread_id'] in eligible}
    for row in rows:
        tid = row['thread_id']
        current = states(row)
        previous = state['observed'].get(tid, [])
        # Legacy state has no source IDs: baseline known threads once. Keep
        # legacy queued deliveries and their original HTTP key for safe retries.
        if legacy and tid in state['observed']:
            previous = current
        # Only the first successful snapshot is a baseline.
        if initialized:
            for identity in current:
                status = json.loads(identity)[1]
                if identity not in previous and identity not in state['sent'] and identity not in state['pending']:
                    event = {k: row[k] for k in ('thread_id', 'project_id', 'project_title', 'thread_title')}
                    event.update(state=status, at=now())
                    state['pending'][identity] = {'event': event, 'attempts': 0, 'next_attempt': 0}
        state['observed'][tid] = sorted(set(previous) | set(current))
    state['last_cycle'] = now()
    save_state(path, state)
    if credentials is None:
        LOG.info('Keychain item unavailable or invalid: service=%s account=%s; no POST', *TARGETS[target])
        return state
    for identity, item in list(state['pending'].items()):
        if item['next_attempt'] > tick:
            continue
        if send(item['event'], credentials, identity):
            state['sent'].append(identity)
            del state['pending'][identity]
            LOG.info('%s webhook event delivered', target)
        else:
            item['attempts'] += 1
            item['next_attempt'] = tick + min(3600, 60 * 2 ** min(item['attempts'] - 1, 6))
        save_state(path, state)
    return state


def enabled_targets():
    path = HOME / 'config/notify.json'
    if not path.exists():
        return list(TARGETS)
    config = json.loads(path.read_text())
    targets = config['enabled_targets']
    if not isinstance(targets, list) or any(t not in TARGETS for t in targets):
        raise ValueError('Invalid target configuration')
    return list(dict.fromkeys(targets))


def target_path(target):
    return RUN / ('notify-state.json' if target == 'openbot' else 'notify-grokbot-state.json')


def dual_cycle(rows):
    enabled = enabled_targets()
    registry = RUN / 'notify-targets.json'
    previous = json.loads(registry.read_text()) if registry.exists() else ['openbot']
    def run(target):
        try:
            path = target_path(target)
            # Baseline a re-enabled target without replaying its old queue.
            # A new target uses cycle's first-snapshot baseline instead.
            if target not in previous and path.exists():
                state = read_state(path)
                state['pending'] = {}
                for row in rows:
                    tid = row['thread_id']
                    state['observed'][tid] = sorted(set(state['observed'].get(tid, [])) | set(states(row)))
                save_state(path, state)
            credentials = keychain(True, target)
            cycle(path, rows, credentials,
                  send=lambda event, creds, identity: accepted(target, deliver(event, creds, identity, target)), target=target)
            return target
        except Exception:
            LOG.error('%s cycle failed; details suppressed', target)
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        prepared = list(pool.map(run, enabled))
    # Persist only completed baselines; interrupted preparation must be retried.
    save_state(registry, [target for target in prepared if target is not None])


def watch():
    with (RUN / 'notify.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('Watcher already running')
            return 0
        stopped = threading.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stopped.set())
        LOG.info('Watcher started')
        while not stopped.is_set():
            try:
                dual_cycle(snapshot())
            except Exception:
                # Fail closed on corrupt state/schema changes, without replaying events.
                LOG.error('Cycle failed; details suppressed; retrying in 60 seconds')
            stopped.wait(60)
        LOG.info('Watcher stopped')
    return 0


def launchctl(*args):
    return subprocess.run(['/bin/launchctl', *args], capture_output=True, timeout=20).returncode


def loaded():
    return launchctl('print', f'gui/{os.getuid()}/{LABEL}') == 0


def install():
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    ignored_ids = {'20517ce6-e7c5-435c-bcbd-c49e4ecb8f28', '01a1d617-e6dd-7141-a13d-5a022ec27a44'}
    ignored_ids.update(os.environ.get('SPECTRUM_NOTIFY_IGNORE_THREADS', '').split(','))
    if PLIST.exists():
        with PLIST.open('rb') as stream:
            old = plistlib.load(stream)
        ignored_ids.update(old.get('EnvironmentVariables', {}).get('SPECTRUM_NOTIFY_IGNORE_THREADS', '').split(','))
    ignored_ids.update(os.environ.get(k, '') for k in ('T3CODE_THREAD_ID', 'CODEX_THREAD_ID'))
    ignored = ','.join(sorted(filter(None, ignored_ids)))
    config = {'Label': LABEL, 'ProgramArguments': [str(BINARY), 'notify', 'watch'],
              'KeepAlive': True, 'RunAtLoad': True, 'ThrottleInterval': 60,
              'EnvironmentVariables': {'PATH': str(Path(sys.executable).parent) + ':/usr/bin:/bin',
                                       'SPECTRUM_NOTIFY_IGNORE_THREADS': ignored,
                                       'SPECTRUM_HOME': str(HOME)},
              'StandardOutPath': str(RUN / 'notify.stdout.log'),
              'StandardErrorPath': str(RUN / 'notify.stderr.log')}
    if loaded() and launchctl('bootout', f'gui/{os.getuid()}/{LABEL}') != 0:
        print('Unable to unload existing LaunchAgent')
        return 1
    with PLIST.open('wb') as stream:
        plistlib.dump(config, stream)
    if launchctl('bootstrap', f'gui/{os.getuid()}', str(PLIST)) != 0:
        print('LaunchAgent written but loading failed')
        return 1
    print('LaunchAgent installed and loaded')
    return 0


def main(args):
    parser = argparse.ArgumentParser(prog='spectrum notify')
    parser.add_argument('command', choices=('watch', 'test', 'status', 'install', 'uninstall'))
    command = parser.parse_args(args).command
    setup()
    try:
        if command == 'watch':
            return watch()
        if command == 'install':
            return install()
        if command == 'uninstall':
            if loaded() and launchctl('bootout', f'gui/{os.getuid()}/{LABEL}') != 0:
                print('Unable to unload LaunchAgent; plist retained')
                return 1
            PLIST.unlink(missing_ok=True)
            print('LaunchAgent unloaded and removed')
            return 0
        if command == 'status':
            print('LaunchAgent loaded:', 'yes' if loaded() else 'no')
            with (RUN / 'notify.lock').open('a') as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    running = False
                except BlockingIOError:
                    running = True
            print('Watcher running:', 'yes' if running else 'no')
            enabled = enabled_targets()
            for target in TARGETS:
                print(f'{target} enabled:', 'yes' if target in enabled else 'no')
                print(f'{target} Keychain item exists:', 'yes' if keychain(target=target) else 'no')
                state = read_state(target_path(target))
                print(f'{target} Last cycle:', state.get('last_cycle') or 'never')
                print(f'{target} Events sent:', len(state['sent']))
                print(f'{target} Events pending:', len(state['pending']))
            return 0
        event = dict(thread_id='spectrum-notify-test-' + str(time.time_ns()), project_id='spectrum',
                     project_title='Spectrum', thread_title='Webhook test', state='test', at=now())
        identity = json.dumps([event['thread_id'], 'test'], separators=(',', ':'))
        def test_target(target):
            credentials = keychain(True, target)
            if credentials is None:
                return target, None, False
            status = deliver(event, credentials, identity, target)
            return target, status, accepted(target, status)
        enabled = enabled_targets()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(test_target, enabled))
        for target, status, success in results:
            print(f'{target}: HTTP {status}' if status is not None else f'{target}: not sent / delivery failed')
        return 0 if results and all(result[2] for result in results) else 1

    except Exception:
        LOG.error('Command failed; details suppressed')
        print('Notify command failed; see notify.log (sanitized diagnostics)', file=sys.stderr)
        return 1
