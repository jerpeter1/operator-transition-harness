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


resume05 = load_source('resume-ha-window05.py', 'resume_ha_window05')
stop05 = load_source('park-final-ha-window05-v3.py', 'park_final_ha_window05')
stop04 = load_source('park-final-ha-window04-v3.py', 'park_final_ha_window04')
WORKSPACE = Path(__file__).resolve().parents[3]
RUNROOT = WORKSPACE / 'lab/private/lvms-full-20261116-policy1'
BASE = RUNROOT
CLOSED04 = RUNROOT / 'closed-window04-combined/case-window-04'


class Window05SourceTests(unittest.TestCase):
    def test_prior_window04_stop_and_raw_validate_from_actual_closed_fixture(self):
        plan = stop05.park.read_json(BASE / 'plan.json', 'plan')
        stop_bytes = (CLOSED04 / 'lvms-final-ha-stop-window04-v3-result.json').read_bytes()
        raw_bytes = (CLOSED04 / 'final-ha-offline-host-raw-v3.json').read_bytes()

        result, raw = stop05.validate_pinned_prior_stop_raw(BASE, plan, stop_bytes, raw_bytes)

        self.assertEqual(result['schema'], 'lvms-final-ha-stop-window04-v3-result-v1')
        self.assertEqual(raw['host_boot_id'], stop05.PRIOR_HOST_BOOT_ID)
        self.assertTrue(raw['auto_stop_timer']['active'])
        self.assertEqual(raw['auto_stop_timer']['on_boot_interval_us'], 4 * 60 * 60 * 1_000_000)
        self.assertEqual(len(raw['domains']), 6)
        self.assertEqual(len(raw['backing_file_metadata']), 19)
        self.assertEqual(len(result['media_sha256']), 3)

    def test_window04_full_binding_accepts_actual_five_volumes_and_three_pool_mounts(self):
        plan = stop04.park.read_json(BASE / 'plan.json', 'plan')
        now = datetime_module.datetime(2026, 11, 17, 4, 30, tzinfo=datetime_module.timezone.utc)
        real_datetime = datetime_module.datetime

        class FrozenDateTime(real_datetime):
            @classmethod
            def now(cls, tz=None):
                return now if tz is not None else now.replace(tzinfo=None)

        stop04.dt = types.SimpleNamespace(datetime=FrozenDateTime,
                                          timezone=datetime_module.timezone,
                                          timedelta=datetime_module.timedelta)
        real_read_text = Path.read_text

        def read_text(path, *args, **kwargs):
            if str(path) == '/proc/sys/kernel/random/boot_id':
                return '10901453-9c71-4f06-a1d7-f1c64bcbd088\n'
            return real_read_text(path, *args, **kwargs)

        real_read_plain_bytes = stop04.park.read_plain_bytes

        def read_plain_bytes(path, label):
            path = Path(path)
            closed_root = RUNROOT / 'closed-window04-combined'
            if not path.exists() and (closed_root / path.name).is_file():
                path = closed_root / path.name
            return real_read_plain_bytes(path, label)

        try:
            with mock.patch.object(Path, 'read_text', read_text), \
                 mock.patch.object(stop04.park, 'read_plain_bytes', read_plain_bytes):
                binding = stop04.validate_window_binding(BASE, CLOSED04, plan)
        finally:
            stop04.dt = datetime_module

        self.assertEqual(binding['cloud_binding_volume_ids'], {
            'vol-01d1c97c421826640', 'vol-02f0cb57ffb7fd959',
            'vol-07d7dd7f0e30e6ec9', 'vol-0b1cdbb6963a71b25',
            'vol-0feed281b9c216829'})
        self.assertEqual({row['volume_id'] for row in binding['prestart']['pool_mounts']}, {
            'vol-02f0cb57ffb7fd959', 'vol-0b1cdbb6963a71b25', 'vol-0feed281b9c216829'})
        self.assertEqual(binding['prior_stop_sha256'], stop04.PRIOR_STOP_SHA256)

    def test_window05_scope_and_graceful_stop_guards_are_independent(self):
        self.assertEqual(stop05.WINDOW_ID, 'case-window-05')
        self.assertEqual(stop05.WINDOW_DIRNAME, 'case-window-05')
        self.assertEqual(stop05.PRIOR_STOP, 'lvms-window04-stop-v3-result.json')
        self.assertEqual(stop05.PRIOR_HOST_RAW, 'lvms-window04-offline-host-raw-v3.json')
        self.assertEqual(stop05.RESULT_SCHEMA, 'lvms-final-ha-stop-window05-v3-result-v1')
        self.assertEqual(stop05.SHUTDOWN_BUDGET_SECONDS, 360)
        self.assertEqual(stop05.DEADLINE_RESERVE_SECONDS, 15)
        for marker in ('cleanup05', 'cleanup-coordinator5.py', 'check-cleanup-live5.py',
                       'mint-cleanup-continuity5.py', 'runtime5', 'lvms03_cleanup_successor.py'):
            self.assertIn(marker, stop05.ACTIVE_PROCESS_MARKERS)
        self.assertEqual(resume05.STOP_RESULT, stop05.PRIOR_STOP)
        self.assertEqual(resume05.HOST_RAW, stop05.PRIOR_HOST_RAW)
        self.assertEqual(resume05.OLD_BOOT_ID, stop05.PRIOR_HOST_BOOT_ID)
        self.assertIn("permanent.strip()", (SOURCE_DIR / 'resume-ha-window05.py').read_text())


if __name__ == '__main__':
    unittest.main()
