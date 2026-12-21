import argparse
import contextlib
import importlib.util
import io
from pathlib import Path
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location('drill_report', Path(__file__).parents[1] / 'scripts/drill-report.py')
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

ARGS = ['control-plane', '--started', '2026-12-05T19:33:09-06:00', '--finished', '2026-12-05T19:47:50-06:00',
        '--phase', 'machine=73', '--phase', 'etcd=6']


class MetricsTest(unittest.TestCase):
    def test_a_pass_records_the_success(self):
        body = MODULE.metrics(1000, 1600, True, [('machine', 73.4)])
        self.assertEqual(
            'recovery_drill_last_attempt_timestamp_seconds 1600\n'
            'recovery_drill_duration_seconds 600\n'
            'recovery_drill_phase_duration_seconds{phase="machine"} 73\n'
            'recovery_drill_last_success_timestamp_seconds 1600\n', body)

    def test_a_failure_leaves_the_last_success_alone(self):
        self.assertNotIn('last_success', MODULE.metrics(1000, 1600, False, []))

    def test_tiers_are_reported_from_the_drill_start(self):
        body = MODULE.metrics(1000, 9000, True, [], [('1', 4600.0), ('2', 8000.0)])
        self.assertIn('recovery_drill_tier_recovery_seconds{tier="1"} 3600\n', body)
        self.assertIn('recovery_drill_tier_recovery_seconds{tier="2"} 7000\n', body)

    def test_tiers_must_be_known_and_timed(self):
        self.assertEqual('1', MODULE.parse_tier('1=2026-12-20T15:30:00+00:00')[0])
        for text in ('3=2026-12-20T15:30:00+00:00', '1=soon', '1', 'tier1=2026-12-20T15:30:00+00:00'):
            with self.subTest(text=text), self.assertRaises(argparse.ArgumentTypeError):
                MODULE.parse_tier(text)

    def test_phases_must_be_named_durations(self):
        self.assertEqual(('recovery-set', 13.0), MODULE.parse_phase('recovery-set=13'))
        for text in ('machine', 'Machine=1', 'machine=soon', 'machine=-1', '=5', 'a"b=1'):
            with self.subTest(text=text), self.assertRaises(argparse.ArgumentTypeError):
                MODULE.parse_phase(text)


class MainTest(unittest.TestCase):
    def run_main(self, argv):
        with mock.patch.object(MODULE, 'push') as push, contextlib.redirect_stdout(io.StringIO()):
            MODULE.main(argv)
        return push

    def test_pushes_to_the_drill_group(self):
        push = self.run_main(ARGS + ['--passed', '--pushgateway', 'http://pushgateway:9091'])
        url, drill, body = push.call_args.args
        self.assertEqual(('http://pushgateway:9091', 'control-plane'), (url, drill))
        self.assertIn('recovery_drill_duration_seconds 881\n', body)
        self.assertIn('recovery_drill_last_success_timestamp_seconds 1796521670\n', body)

    def test_port_forward_is_closed_after_the_push(self):
        process = mock.Mock()
        with mock.patch.object(MODULE, 'forward', return_value=(process, 'http://127.0.0.1:1')):
            push = self.run_main(ARGS + ['--failed'])
        self.assertEqual('http://127.0.0.1:1', push.call_args.args[0])
        process.terminate.assert_called_once()

    def test_rejects_inconsistent_input(self):
        for argv in (ARGS,
                     ARGS + ['--passed', '--failed'],
                     ['rebuild', '--passed', '--started', '2026-12-05T20:00:00', '--finished', '2026-12-05T19:00:00'],
                     ARGS + ['--passed', '--phase', 'etcd=1'],
                     ARGS + ['--passed', '--tier', '1=2026-12-05T19:40:00-06:00', '--tier', '1=2026-12-05T19:41:00-06:00'],
                     ARGS + ['--passed', '--tier', '2=2026-12-05T20:00:00-06:00'],
                     ['soak', '--passed', '--started', '2026-12-05T19:00:00', '--finished', '2026-12-05T20:00:00']):
            with self.subTest(argv=argv), self.assertRaises(SystemExit), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.run_main(argv)


if __name__ == '__main__':
    unittest.main()
