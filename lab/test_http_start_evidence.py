import base64
import datetime as dt
import hashlib
import json
import inspect
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

import http_start_evidence as evidence
from observation_protocol import make_protocol, protocol_sha256


class HTTPStartEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.p = Path(self.temp.name) / 'gitops-full-20261112-serial3h'
        self.p.mkdir(mode=0o700)
        self.protocol = make_protocol(self.p.name, 10800)
        self.patcher = mock.patch.dict(sys.modules, {
            'protocol_binding': types.SimpleNamespace(verify=lambda directory: self.protocol)})
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.fixture = {'url': 'https://fixture.test/', 'expected_body_sha256': 'a' * 64}
        self.proof = {'pid': 42, 'proc_start_ticks': '1234',
                      'observation_protocol_sha256': protocol_sha256(self.protocol),
                      'duration_seconds': 10800, 'model': 'fixed-cadence-bounded', 'max_in_flight': 6,
                      'url': self.fixture['url'], 'expected_sha256': 'a' * 64,
                      'probe_script_sha256': 'b' * 64, 'proc_cmdline_sha256': 'c' * 64,
                      'started_utc': '2026-11-12T21:33:59+00:00',
                      'proof_observed_utc': '2026-11-12T21:35:00+00:00'}
        self.header = {'type': 'start', 'model': 'fixed-cadence-bounded',
                       'started_utc': self.proof['started_utc'], 'duration_seconds': 10800.0,
                       'interval_seconds': 1.0, 'timeout_seconds': 5.0, 'max_in_flight': 6,
                       'url': self.fixture['url'], 'expected_status': 200,
                       'expected_body_sha256': 'a' * 64}
        self.window = {'parking_start_utc': '2026-11-13T00:56:30+00:00'}
        self.failed = {'exit': 1, 'stderr': "Traceback\nModuleNotFoundError: No module named 'protocol_binding'\n",
                       'observed_utc': '2026-11-12T21:34:01+00:00',
                       'stdout': json.dumps({'http_tls_body_preflight': {
                           'ok': True, 'http_status': 200, 'body_sha256': 'a' * 64,
                           'finished_utc': '2026-11-12T21:33:58+00:00'}})}
        self.write('fixture-ready.json', self.fixture)
        self.write('window.json', self.window)
        self.write('http-process.json', self.proof)

    def write(self, name, value):
        path = self.p / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        data = value if isinstance(value, bytes) else json.dumps(value).encode()
        path.write_bytes(data)
        path.chmod(0o600)

    def recovery(self):
        self.write('http-start-receipt.json', self.failed)
        self.write('source-revisions/http-start-proof-failure.json', self.failed)
        self.write(evidence.SNAPSHOT + '/start-http.py', b'# original broken post-launch proof import\n')
        self.write(evidence.SNAPSHOT + '/generated-source-manifest.json', {
            'run': self.p.name, 'observation_protocol_sha256': protocol_sha256(self.protocol),
            'files': {'start-http.py': evidence.digest(evidence.raw(self.p, evidence.SNAPSHOT + '/start-http.py'))}})
        self.write(evidence.SNAPSHOT + '/fixture-ready.json', self.fixture)
        self.write(evidence.SNAPSHOT + '/window.json', self.window)
        self.write(evidence.VERIFIER, Path(evidence.__file__).read_bytes())
        header = json.dumps(self.header).encode()
        output = {'verified_utc': '2026-11-12T21:40:00+00:00', 'proof': dict(self.proof),
                  'process_started_unix_seconds': dt.datetime.fromisoformat(self.proof['started_utc']).timestamp(),
                  'raw_header_base64': base64.b64encode(header).decode(),
                  'raw_header_sha256': evidence.digest(header), 'live_process_verified': True,
                  'other_guests_off': True, 'worker_restarted': False, 'clock_reset': False}
        self.write(evidence.VERIFICATION, {'exit': 0, 'output': output})
        transport_name = 'transport-logs/ssh-verification.json'
        self.write(transport_name, {'returncode': 0, 'stdout_tail': json.dumps(output),
                                    'command_sha256': 'd' * 64})
        accepted = {'schema': 'http-start-recovery-v1', 'run': self.p.name,
                    'original_launcher_exit': 1, 'ownership_verification_exit': 0,
                    'accepted_utc': '2026-11-12T21:40:01+00:00',
                    'declaration_sha256': protocol_sha256(self.protocol),
                    'proof_sha256': evidence.digest(evidence.canonical(self.proof)),
                    'raw_header_sha256': evidence.digest(header),
                    'verification_transport_receipt': transport_name,
                    'verification_transport_sha256': evidence.digest(evidence.raw(self.p, transport_name)),
                    'verification_command_sha256': 'd' * 64}
        for field, name in {
            'original_receipt_sha256': 'http-start-receipt.json',
            'original_manifest_sha256': evidence.SNAPSHOT + '/generated-source-manifest.json',
            'launch_source_sha256': evidence.SNAPSHOT + '/start-http.py',
            'fixture_snapshot_sha256': evidence.SNAPSHOT + '/fixture-ready.json',
            'window_sha256': 'window.json', 'verification_receipt_sha256': evidence.VERIFICATION,
            'verifier_source_sha256': evidence.VERIFIER,
        }.items():
            accepted[field] = evidence.digest(evidence.raw(self.p, name))
        self.write(evidence.ACCEPTANCE, accepted)
        return accepted

    def test_original_success_keeps_actual_exit_and_proof(self):
        self.write('http-start-receipt.json', {'exit': 0, 'stdout': json.dumps({'http_process': self.proof})})
        resolved = evidence.resolve_http_start(self.p)
        self.assertEqual(resolved['proof'], self.proof)
        self.assertEqual(resolved['provenance']['mode'], 'original-launch')
        self.assertEqual(resolved['provenance']['harness_interventions'], [])

    def test_verified_recovery_preserves_failed_launcher_and_same_clock(self):
        self.recovery()
        before = evidence.raw(self.p, 'http-start-receipt.json')
        resolved = evidence.resolve_http_start(self.p)
        self.assertEqual(evidence.raw(self.p, 'http-start-receipt.json'), before)
        self.assertEqual(resolved['provenance']['original_launcher_exit'], 1)
        self.assertEqual(resolved['provenance']['mode'], 'verified-existing-worker')
        self.assertEqual(resolved['proof']['started_utc'], self.proof['started_utc'])
        self.assertFalse(resolved['provenance']['harness_interventions'][0]['worker_restarted'])

    def test_generic_recovered_flag_cannot_bypass_missing_typed_proof(self):
        self.write('http-start-receipt.json', dict(self.failed, recovered_existing_process=True))
        with self.assertRaises(ValueError):
            evidence.resolve_http_start(self.p)

    def test_interim_exit_zero_cannot_erase_an_archived_failed_launcher(self):
        self.write('source-revisions/http-start-proof-failure.json', self.failed)
        self.write('http-start-receipt.json', {'exit': 0, 'stdout': json.dumps({'http_process': self.proof})})
        with self.assertRaisesRegex(ValueError, 'archived failed launcher'):
            evidence.resolve_http_start(self.p)

    def test_mismatched_hashes_pid_header_declaration_and_exit_are_rejected(self):
        accepted = self.recovery()
        changes = {'original_receipt_sha256': '0' * 64, 'raw_header_sha256': '0' * 64,
                   'proof_sha256': '0' * 64, 'declaration_sha256': '0' * 64,
                   'ownership_verification_exit': 1, 'original_launcher_exit': 0,
                   'verification_transport_receipt': '../elsewhere.json'}
        for key, value in changes.items():
            self.write(evidence.ACCEPTANCE, dict(accepted, **{key: value}))
            with self.subTest(key=key), self.assertRaises(ValueError):
                evidence.resolve_http_start(self.p)
        self.write(evidence.ACCEPTANCE, accepted)
        self.write('http-process.json', dict(self.proof, pid=43))
        with self.assertRaises(ValueError):
            evidence.resolve_http_start(self.p)

    def test_unexpected_failure_or_changed_full_log_header_is_rejected(self):
        self.recovery()
        self.write('http-continuous.jsonl', b'{"type":"another-header"}\n')
        with self.assertRaises(ValueError):
            evidence.resolve_http_start(self.p)
        (self.p / 'http-continuous.jsonl').unlink()
        self.write('http-start-receipt.json', dict(self.failed, stderr='Some other failure'))
        with self.assertRaisesRegex(ValueError, 'Unexpected launch failure'):
            evidence.resolve_http_start(self.p)

    def test_restarted_process_cannot_pass_even_with_matching_receipt_hashes(self):
        accepted = self.recovery()
        verification = evidence.read(self.p, evidence.VERIFICATION)
        verification['output']['process_started_unix_seconds'] += 60
        self.write(evidence.VERIFICATION, verification)
        name = accepted['verification_transport_receipt']
        transport = evidence.read(self.p, name)
        transport['stdout_tail'] = json.dumps(verification['output'])
        self.write(name, transport)
        accepted['verification_receipt_sha256'] = evidence.digest(evidence.raw(self.p, evidence.VERIFICATION))
        accepted['verification_transport_sha256'] = evidence.digest(evidence.raw(self.p, name))
        self.write(evidence.ACCEPTANCE, accepted)
        with self.assertRaisesRegex(ValueError, 'not born at the original HTTP start'):
            evidence.resolve_http_start(self.p)

    def test_injected_remote_execution_validator_rejects_wrong_or_duplicate_parameters(self):
        namespace = {}
        exec(inspect.getsource(evidence.validate_execution_identity), namespace)
        check = namespace['validate_execution_identity']
        root = self.protocol['remote_root']
        argv = ['python3', root + '/probe-http.py', '--output', root + '/http-continuous.jsonl',
                '--url', self.fixture['url'], '--expected-sha256', self.fixture['expected_body_sha256']]
        check(argv, root, self.fixture)
        for flag in ['--output', '--url', '--expected-sha256']:
            bad = list(argv)
            bad[bad.index(flag) + 1] = 'different'
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                check(bad, root, self.fixture)
            with self.subTest(duplicate=flag), self.assertRaises(ValueError):
                check(argv + [flag, argv[argv.index(flag) + 1]], root, self.fixture)
        with self.assertRaises(ValueError):
            check(argv + [root + '/probe-http.py'], root, self.fixture)



    def test_digest_only_new_receipt_is_accepted_via_hash_binding(self):
        # New producer/consumer contract: transport has no stdout_tail, only digest+bytes
        accepted = self.recovery()
        # Replace old transport with digest-only new receipt
        name = accepted['verification_transport_receipt']
        verification = evidence.read(self.p, evidence.VERIFICATION)
        observed = verification['output']
        # Simulate new transport log as serial_ssh_transport would write (no tail)
        raw_stdout = json.dumps(observed, sort_keys=True, separators=(',', ':')).encode()
        new_transport = {
            'returncode': 0,
            'command_sha256': 'd' * 64,
            'stdout_bytes': len(raw_stdout),
            'stdout_sha256': hashlib.sha256(raw_stdout).hexdigest(),
            'stderr_bytes': 0,
            'stderr_sha256': hashlib.sha256(b'').hexdigest(),
            'host_key_alias': 'test-alias',
            'started_utc': '2026-11-12T21:40:00+00:00',
            'finished_utc': '2026-11-12T21:40:01+00:00',
            'elapsed_seconds': 0.5,
        }
        self.write(name, new_transport)
        accepted['verification_transport_sha256'] = evidence.digest(evidence.raw(self.p, name))
        self.write(evidence.ACCEPTANCE, accepted)
        resolved = evidence.resolve_http_start(self.p)
        self.assertEqual(resolved['proof'], self.proof)
        self.assertEqual(resolved['provenance']['mode'], 'verified-existing-worker')
        # Ensure raw tail not present/leaked
        self.assertNotIn('stdout_tail', evidence.read(self.p, name))
        self.assertNotIn('stderr_tail', evidence.read(self.p, name))

    def test_digest_only_tampered_hash_or_length_or_command_is_rejected(self):
        accepted = self.recovery()
        name = accepted['verification_transport_receipt']
        verification = evidence.read(self.p, evidence.VERIFICATION)
        observed = verification['output']
        raw_stdout = json.dumps(observed, sort_keys=True, separators=(',', ':')).encode()
        base = {
            'returncode': 0,
            'command_sha256': 'd' * 64,
            'stdout_bytes': len(raw_stdout),
            'stdout_sha256': hashlib.sha256(raw_stdout).hexdigest(),
            'stderr_bytes': 0,
            'stderr_sha256': hashlib.sha256(b'').hexdigest(),
            'host_key_alias': 'test-alias',
            'started_utc': '2026-11-12T21:40:00+00:00',
            'finished_utc': '2026-11-12T21:40:01+00:00',
            'elapsed_seconds': 0.5,
        }
        # tampered hash
        tampered = dict(base, stdout_sha256='0'*64)
        self.write(name, tampered)
        accepted['verification_transport_sha256'] = evidence.digest(evidence.raw(self.p, name))
        self.write(evidence.ACCEPTANCE, accepted)
        with self.assertRaises(ValueError):
            evidence.resolve_http_start(self.p)
        # tampered length
        tampered2 = dict(base, stdout_bytes=base['stdout_bytes']+1)
        self.write(name, tampered2)
        accepted['verification_transport_sha256'] = evidence.digest(evidence.raw(self.p, name))
        self.write(evidence.ACCEPTANCE, accepted)
        with self.assertRaises(ValueError):
            evidence.resolve_http_start(self.p)
        # tampered command hash
        tampered3 = dict(base, command_sha256='e'*64)
        self.write(name, tampered3)
        accepted['verification_transport_sha256'] = evidence.digest(evidence.raw(self.p, name))
        # also need to keep acceptance command hash consistent with old, so mismatch should be caught
        self.write(evidence.ACCEPTANCE, accepted)  # still expects d*64
        with self.assertRaises(ValueError):
            evidence.resolve_http_start(self.p)
        # malformed record missing digest
        malformed = {'returncode': 0, 'command_sha256': 'd'*64}
        self.write(name, malformed)
        accepted['verification_transport_sha256'] = evidence.digest(evidence.raw(self.p, name))
        self.write(evidence.ACCEPTANCE, accepted)
        with self.assertRaises(ValueError):
            evidence.resolve_http_start(self.p)
        # missing tail must not be treated as success (new format required)
        empty = {'returncode': 0, 'command_sha256': 'd'*64, 'stdout_bytes': 0, 'stderr_bytes': 0}
        self.write(name, empty)
        accepted['verification_transport_sha256'] = evidence.digest(evidence.raw(self.p, name))
        self.write(evidence.ACCEPTANCE, accepted)
        with self.assertRaises(ValueError):
            evidence.resolve_http_start(self.p)

    def test_create_recovery_acceptance_roundtrip_with_canonical_transport(self):
        # Regression through actual create_recovery_acceptance: mock only host_python/transport,
        # then resolve after canonical disk roundtrip without patching command_sha256
        import importlib.util
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / 'workspace'
        run_dir = root / 'lab' / 'private' / self.p.name
        run_dir.mkdir(parents=True, mode=0o700)
        root.mkdir(parents=True, exist_ok=True)
        root.chmod(0o700)
        (root / 'repos' / 'transition-readiness').mkdir(parents=True, exist_ok=True)
        # minimal fixtures
        (run_dir / 'fixture-ready.json').write_bytes(json.dumps(self.fixture).encode())
        (run_dir / 'fixture-ready.json').chmod(0o600)
        (run_dir / 'window.json').write_bytes(json.dumps(self.window).encode())
        (run_dir / 'window.json').chmod(0o600)
        (run_dir / 'http-process.json').write_bytes(json.dumps(self.proof).encode())
        (run_dir / 'http-process.json').chmod(0o600)
        (run_dir / 'http-start-receipt.json').write_bytes(json.dumps(self.failed).encode())
        (run_dir / 'http-start-receipt.json').chmod(0o600)
        (run_dir / 'source-revisions').mkdir(parents=True, exist_ok=True)
        (run_dir / 'source-revisions' / 'http-start-proof-failure.json').write_bytes(json.dumps(self.failed).encode())
        (run_dir / 'source-revisions' / 'http-start-proof-failure.json').chmod(0o600)
        import types, sys
        orig_proto = self.protocol
        exp_remote = "/home/ec2-user/" + run_dir.name
        patched_proto = {**orig_proto, 'run': run_dir.name, 'remote_root': exp_remote, 'storage_root': "/var/lib/libvirt/images/" + run_dir.name}
        snap = run_dir / 'source-revisions' / 'before-http-recovery-support'
        snap.mkdir(parents=True, exist_ok=True)
        # write snapshot files that create_recovery_acceptance will verify
        (snap / 'start-http.py').write_bytes(b'# start')
        (snap / 'start-http.py').chmod(0o600)
        (snap / 'generated-source-manifest.json').write_bytes(json.dumps({'run': run_dir.name, 'observation_protocol_sha256': protocol_sha256(patched_proto), 'files': {'start-http.py': hashlib.sha256(b'# start').hexdigest()}}).encode())
        (snap / 'generated-source-manifest.json').chmod(0o600)
        (snap / 'fixture-ready.json').write_bytes(json.dumps(self.fixture).encode())
        (snap / 'fixture-ready.json').chmod(0o600)
        (snap / 'window.json').write_bytes(json.dumps(self.window).encode())
        (snap / 'window.json').chmod(0o600)
        (run_dir / 'generated-source-manifest.json').write_bytes(json.dumps({'run': run_dir.name, 'observation_protocol_sha256': protocol_sha256(patched_proto), 'files': {'start-http.py': hashlib.sha256(b'# start').hexdigest()}}).encode())
        (run_dir / 'generated-source-manifest.json').chmod(0o600)
        (run_dir / 'start-http.py').write_bytes(b'# start')
        (run_dir / 'start-http.py').chmod(0o600)
        # probe script
        lab_src = Path(evidence.__file__).parent
        (root / 'repos' / 'transition-readiness' / 'lab').mkdir(parents=True, exist_ok=True)
        (root / 'repos' / 'transition-readiness' / 'lab' / 'probe-http.py').write_bytes((lab_src / 'probe-http.py').read_bytes() if (lab_src / 'probe-http.py').exists() else b'# probe')
        # Mock common.host_python to return canonical observed
        header = json.dumps(self.header).encode()
        observed = {'verified_utc': '2026-11-12T21:40:00+00:00', 'proof': dict(self.proof),
                    'process_started_unix_seconds': dt.datetime.fromisoformat(self.proof['started_utc']).timestamp(),
                    'raw_header_base64': base64.b64encode(header).decode(),
                    'raw_header_sha256': hashlib.sha256(header).hexdigest(), 'live_process_verified': True,
                    'other_guests_off': True, 'worker_restarted': False, 'clock_reset': False}
        canonical_stdout = json.dumps(observed, sort_keys=True, separators=(',', ':')).encode()
        # Provide a real transport log that matches that canonical stdout
        tl_dir = run_dir / 'transport-logs'
        tl_dir.mkdir(mode=0o700, exist_ok=True)
        import hashlib as _hl
        cmd = 'mock-verification-command'
        cmd_hash = _hl.sha256(cmd.encode()).hexdigest()
        rec = {'returncode': 0, 'command_sha256': cmd_hash, 'stdout_bytes': len(canonical_stdout), 'stdout_sha256': _hl.sha256(canonical_stdout).hexdigest(), 'stderr_bytes': 0, 'stderr_sha256': _hl.sha256(b'').hexdigest(), 'host_key_alias': 'alias', 'started_utc': '2026-11-12T21:40:00+00:00', 'finished_utc': '2026-11-12T21:40:01+00:00', 'elapsed_seconds': 0.5}
        (tl_dir / 'ssh-20261112T214000-abc.json').write_text(json.dumps(rec))
        (tl_dir / 'ssh-20261112T214000-abc.json').chmod(0o600)
        # Patch protocol_binding for this run_dir
        with mock.patch.dict(sys.modules, {'protocol_binding': types.SimpleNamespace(verify=lambda d: patched_proto)}):
            with mock.patch.dict('os.environ', {'GITOPS_PROJECT_ROOT': str(root), 'GITOPS_RUN_DIR': str(run_dir)}):
                import importlib
                common_mod = types.ModuleType('common')
                def fake_host_python(script, timeout):
                    # verify script uses canonical stdout
                    self.assertIn("sort_keys=True", script)
                    return observed
                common_mod.host_python = fake_host_python
                with mock.patch.dict(sys.modules, {'common': common_mod}):
                    result = evidence.create_recovery_acceptance(str(root), str(run_dir))
        # Verify no tail leaked and command binding preserved
        acc = json.loads((run_dir / evidence.ACCEPTANCE).read_bytes())
        self.assertEqual(acc['verification_command_sha256'], cmd_hash)
        tlog = json.loads((run_dir / acc['verification_transport_receipt']).read_bytes())
        self.assertNotIn('stdout_tail', tlog)
        self.assertEqual(tlog['stdout_sha256'], hashlib.sha256(canonical_stdout).hexdigest())
        self.assertEqual(tlog['command_sha256'], cmd_hash)
        # Simulate key-order change after disk roundtrip: reload observed and re-dump canonical still matches
        # Resolve in fresh context
        with mock.patch.dict(sys.modules, {'protocol_binding': types.SimpleNamespace(verify=lambda d: patched_proto)}):
            resolved = evidence.resolve_http_start(run_dir)
        self.assertEqual(resolved['provenance']['mode'], 'verified-existing-worker')
        self.assertEqual(resolved['proof'], self.proof)

if __name__ == '__main__':
    unittest.main()
