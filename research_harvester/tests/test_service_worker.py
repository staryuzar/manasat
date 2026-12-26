import unittest

from research_harvester.service_worker import compute_delay_seconds


class ServiceWorkerTests(unittest.TestCase):
    def test_successful_cycle_waits_to_keep_30_second_start_cadence(self):
        self.assertEqual(compute_delay_seconds(30, 18, 0), 12)

    def test_slow_cycle_does_not_overlap_or_add_extra_wait(self):
        self.assertEqual(compute_delay_seconds(30, 37, 0), 0)

    def test_failure_uses_bounded_exponential_backoff(self):
        self.assertEqual(compute_delay_seconds(30, 3, 1), 15)
        self.assertEqual(compute_delay_seconds(30, 3, 2), 30)
        self.assertEqual(compute_delay_seconds(30, 3, 3), 60)
        self.assertEqual(compute_delay_seconds(30, 3, 4), 120)
        self.assertEqual(compute_delay_seconds(30, 3, 5), 120)


if __name__ == "__main__":
    unittest.main()
