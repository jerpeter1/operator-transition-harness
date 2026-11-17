import datetime as datetime_module
import importlib.util
import json
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

LAB = Path(__file__).parent
SOURCE_DIR = LAB / 'lvms-policy-run-20261116'
sys.path[:0] = [str(LAB), str(SOURCE_DIR)]


def load_source(filename, name):
    spec = importlib.util.spec_from_file_location(name, SOURCE_DIR / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


resume06 = load_source('resume-ha-window06.py', 'resume_ha_window06')
stop06 = load_source('park-final-ha-window06-v3.py', 'park_final_ha_window06')
stop05 = load_source('park-final-ha-window05-v3.py', 'park_final_ha_window05_for_window06_fixture')
WORKSPACE = Path(__file__).resolve().parents[3]
RUNROOT = WORKSPACE / 'lab/private/lvms-full-20261116-policy1'
CLOSED05 = RUNROOT / 'closed-window05-combined/case-window-05'


class Window06SourceTests(unittest.TestCase):
    def test_prior_window05_stop_and_raw_validate_actual_closed_pair(self):
        plan = stop06.park.read_json(RUNROOT / 'plan.json', 'plan')
        stop_bytes = (CLOSED05 / 'lvms-final-ha-stop-window05-v3-result.json').read_bytes()
        raw_bytes = (CLOSED05 / 'final-ha-offline-host-raw-v3.json').read_bytes()

        result, raw = stop06.validate_pinned_prior_stop_raw(RUNROOT, plan, stop_bytes, raw_bytes)
        self.assertEqual(result['schema'], 'lvms-final-ha-stop-window05-v3-result-v1')
        self.assertEqual(raw['host_boot_id'], stop06.PRIOR_HOST_BOOT_ID)
        self.assertTrue(raw['auto_stop_timer']['active'])
        self.assertEqual(raw['auto_stop_timer']['on_boot_interval_us'], 4 * 60 * 60 * 1_000_000)
        self.assertEqual(len(raw['domains']), 6)
        self.assertEqual(len(raw['backing_file_metadata']), 19)
        self.assertEqual(len(result['media_sha256']), 3)

        resume_raw = resume06.validate_stop_evidence(
            RUNROOT, plan, result, raw, stop_bytes, raw_bytes)
        self.assertEqual(resume_raw['stop_result_sha256'], stop06.PRIOR_STOP_SHA256)
        self.assertEqual(resume_raw['host_raw_sha256'], stop06.PRIOR_HOST_RAW_SHA256)

    def test_actual_window05_full_binding_preserves_five_attachments_and_three_pools(self):
        plan = stop05.park.read_json(RUNROOT / 'plan.json', 'plan')
        window = json.loads((CLOSED05 / 'window.json').read_bytes())
        start = datetime_module.datetime.fromisoformat(window['started_utc'].replace('Z', '+00:00'))
        now = start + datetime_module.timedelta(minutes=10)
        real_datetime = datetime_module.datetime

        class FrozenDateTime(real_datetime):
            @classmethod
            def now(cls, tz=None):
                return now if tz is not None else now.replace(tzinfo=None)

        real_read_text = Path.read_text

        def read_text(path, *args, **kwargs):
            if str(path) == '/proc/sys/kernel/random/boot_id':
                return window['host_boot_id'] + '\n'
            return real_read_text(path, *args, **kwargs)

        stop05.dt = types.SimpleNamespace(datetime=FrozenDateTime,
                                          timezone=datetime_module.timezone,
                                          timedelta=datetime_module.timedelta)
        real_read_plain_bytes = stop05.park.read_plain_bytes
        prior_files = {
            'lvms-window04-stop-v3-result.json': RUNROOT / 'closed-window04-combined/case-window-04/lvms-final-ha-stop-window04-v3-result.json',
            'lvms-window04-offline-host-raw-v3.json': RUNROOT / 'closed-window04-combined/case-window-04/final-ha-offline-host-raw-v3.json',
        }

        def read_plain_bytes(path, label):
            path = Path(path)
            if not path.exists() and path.name in prior_files:
                path = prior_files[path.name]
            elif not path.exists() and (RUNROOT / 'closed-window05-combined' / path.name).is_file():
                path = RUNROOT / 'closed-window05-combined' / path.name
            return real_read_plain_bytes(path, label)

        try:
            with mock.patch.object(Path, 'read_text', read_text), \
                 mock.patch.object(stop05.park, 'read_plain_bytes', read_plain_bytes):
                binding = stop05.validate_window_binding(RUNROOT, CLOSED05, plan)
        finally:
            stop05.dt = datetime_module

        self.assertEqual(binding['cloud_binding_volume_ids'], {
            'vol-01d1c97c421826640', 'vol-02f0cb57ffb7fd959',
            'vol-07d7dd7f0e30e6ec9', 'vol-0b1cdbb6963a71b25',
            'vol-0feed281b9c216829'})
        self.assertEqual({row['volume_id'] for row in binding['prestart']['pool_mounts']}, {
            'vol-02f0cb57ffb7fd959', 'vol-0b1cdbb6963a71b25', 'vol-0feed281b9c216829'})
        self.assertEqual(binding['prior_stop_sha256'], stop05.PRIOR_STOP_SHA256)

    def test_window06_scope_and_stop_guards_are_bound_to_window05(self):
        self.assertEqual(stop06.WINDOW_ID, 'case-window-06')
        self.assertEqual(stop06.WINDOW_DIRNAME, 'case-window-06')
        self.assertEqual(stop06.PRIOR_STOP, 'lvms-window05-stop-v3-result.json')
        self.assertEqual(stop06.PRIOR_HOST_RAW, 'lvms-window05-offline-host-raw-v3.json')
        self.assertEqual(stop06.PRIOR_HOST_BOOT_ID,
                         '270d3a88-8b6c-4fd9-8742-19487e4f7558')
        self.assertEqual(stop06.RESULT_SCHEMA, 'lvms-final-ha-stop-window06-v3-result-v1')
        self.assertEqual(stop06.SHUTDOWN_BUDGET_SECONDS, 360)
        self.assertEqual(stop06.DEADLINE_RESERVE_SECONDS, 15)
        for marker in ('cleanup06', 'cleanup-coordinator6.py', 'check-cleanup-live6.py',
                       'mint-cleanup-continuity6.py', 'runtime6', 'identity-stability6'):
            self.assertIn(marker, stop06.ACTIVE_PROCESS_MARKERS)
        self.assertEqual(resume06.STOP_RESULT, stop06.PRIOR_STOP)
        self.assertEqual(resume06.HOST_RAW, stop06.PRIOR_HOST_RAW)
        self.assertEqual(resume06.OLD_BOOT_ID, stop06.PRIOR_HOST_BOOT_ID)


if __name__ == '__main__':
    unittest.main()
