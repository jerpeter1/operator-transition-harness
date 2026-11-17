import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

LAB = Path(__file__).parent
sys.path[:0] = [str(LAB), str(LAB / 'lvms-policy-run-20261116')]
SOURCE = LAB / 'lvms-policy-run-20261116/park-final-ha-window04.py'
SPEC = importlib.util.spec_from_file_location('park04', SOURCE)
park = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(park)
WORKSPACE = Path(__file__).resolve().parents[3]
BASE = WORKSPACE / 'lab/private/lvms-full-20261116-policy1'
CLOSED = BASE / 'closed-window03-evidence/case-window-03'


class Window04StopTests(unittest.TestCase):
    def test_actual_closed_window03_stop_raw_timer_provenance(self):
        plan = park.park.read_json(BASE / 'plan.json', 'plan')
        stop_raw = (CLOSED / 'lvms-final-ha-stop-window03-v3-result.json').read_bytes()
        host_raw = (CLOSED / 'final-ha-offline-host-raw.json').read_bytes()

        stop, raw = park.validate_pinned_prior_stop_raw(BASE, plan, stop_raw, host_raw)

        self.assertEqual(stop['schema'], 'lvms-final-ha-stop-window03-v3-result-v1')
        self.assertEqual(raw['host_boot_id'], park.PRIOR_HOST_BOOT_ID)
        self.assertTrue(raw['auto_stop_timer']['active'])
        self.assertEqual(raw['auto_stop_timer']['on_boot_interval_us'], 4 * 60 * 60 * 1_000_000)
        self.assertEqual(raw['auto_stop_timer']['target_service'], 'lab-autostop.service')
        self.assertEqual(len(stop['media_sha256']), 3)
        self.assertEqual(len(raw['backing_file_metadata']), 19)

    def test_stop_result_timer_field_cannot_replace_raw_timer_origin(self):
        timer = {'active': True, 'unit_sha256': 'unit',
                 'on_boot_interval_us': 4 * 60 * 60 * 1_000_000,
                 'target_service': 'lab-autostop.service'}
        binding = {'prior_stop_result': {'auto_stop_timer': timer},
                   'prior_host_raw': {'auto_stop_timer': dict(timer)},
                   'prestart': {'timer_definition': {k: v for k, v in timer.items() if k != 'active'}}}
        self.assertTrue(park.validate_native_timer(timer, binding))
        binding['prior_host_raw']['auto_stop_timer']['unit_sha256'] = 'different'
        with self.assertRaisesRegex(ValueError, 'preserved original unit'):
            park.validate_native_timer(timer, binding)

    def test_current_original_media_pins_revalidate_from_boot_and_join_receipts(self):
        plan = park.park.read_json(BASE / 'plan.json', 'plan')
        pins = park.media_hash_bindings(BASE / 'closed-window03-evidence', plan)
        self.assertEqual(set(pins), {node['media_path'] for node in plan['nodes']})
        self.assertEqual(len(set(pins.values())), 3)
        self.assertTrue(all(len(value) == 64 for value in pins.values()))

    def test_shutdown_requires_full_360_seconds_plus_15_second_deadline_reserve(self):
        deadline = park.dt.datetime(2026, 11, 17, 4, 0, tzinfo=park.dt.timezone.utc)
        before = deadline - park.dt.timedelta(seconds=376)
        exact_reserve = deadline - park.dt.timedelta(seconds=375)
        self.assertGreater(park.require_shutdown_window(before, deadline), 375)
        with self.assertRaisesRegex(ValueError, 'Full bounded clean-shutdown budget'):
            park.require_shutdown_window(exact_reserve, deadline)

    def test_window04_is_independent_and_cleanup_workers_are_active_markers(self):
        self.assertEqual(park.WINDOW_ID, 'case-window-04')
        self.assertEqual(park.WINDOW_DIRNAME, 'case-window-04')
        self.assertEqual(park.INTENT_NAME, 'lvms-final-ha-stop-window04-intent.json')
        self.assertEqual(park.RESULT_SCHEMA, 'lvms-final-ha-stop-window04-result-v1')
        self.assertIn('lvms03_cleanup_successor.py', park.ACTIVE_PROCESS_MARKERS)
        self.assertIn('cleanup04', park.ACTIVE_PROCESS_MARKERS)
        self.assertIn('runtime-readcheck', park.ACTIVE_PROCESS_MARKERS)
        self.assertIn('volume-readcheck', park.ACTIVE_PROCESS_MARKERS)
        self.assertIn("ACTIVE_PROCESS_MARKERS += ('lvms03_cleanup_successor.py'", SOURCE.read_text())

    def test_blocked_case_outcome_remains_eligible_for_bounded_parking(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            values = []
            for label, status in (('LVMS01', 'Observed'), ('LVMS02', 'Observed'),
                                  ('LVMS03', 'Blocked')):
                filename = label.lower() + '.json'
                raw = json.dumps({'run': 'run', 'assessment': status}).encode()
                (base / filename).write_bytes(raw)
                values.append(f'{label}={filename}:{park.sha(raw)}')
            self.assertEqual(park.validate_case_results(base, values, 'run')['LVMS03']['reported_status'],
                             'Blocked')


class CurrentCleanupProcessProtectionTests(unittest.TestCase):
    def test_active_current_producer_blocks_guest_shutdown(self):
        with self.assertRaisesRegex(ValueError,'Active named LVMS case process'):
            park.require_no_active_case_processes('123 python3 /owned/cleanup-source-v1/check-cleanup-live4.py --phase before',own_pid=124)

if __name__ == '__main__':
    unittest.main()
