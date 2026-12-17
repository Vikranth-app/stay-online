"""Unit tests for MouseMoverEngine, motion steps, drift, sleep lock, and auto-stop."""

from __future__ import annotations

import random
import time
import unittest

from stay_online.mover import (
    MouseMoverEngine,
    MoverConfig,
    apply_drift,
    build_motion_steps,
    is_within_schedule,
    parse_hhmm,
    parse_time_12h,
)
from stay_online.updater import parse_version


class FakeMouseBackend:
    """In-memory mock backend that records relative moves, idle time, and keep-awake calls."""

    def __init__(self, idle_seconds: float = 10.0) -> None:
        self.moves: list[tuple[int, int]] = []
        self.idle_seconds = idle_seconds
        self.keep_awake_history: list[bool] = []
        self.cursor_x = 500
        self.cursor_y = 500

    def move_relative(self, dx: int, dy: int) -> None:
        self.moves.append((dx, dy))
        self.cursor_x += dx
        self.cursor_y += dy

    def get_idle_seconds(self) -> float:
        return self.idle_seconds

    def get_cursor_pos(self) -> tuple[int, int]:
        return (self.cursor_x, self.cursor_y)

    def user_move_to(self, x: int, y: int) -> None:
        self.cursor_x = x
        self.cursor_y = y

    def set_keep_awake(self, enabled: bool) -> None:
        self.keep_awake_history.append(enabled)


class TestBuildMotionSteps(unittest.TestCase):
    def test_diagonal_returns_to_origin(self) -> None:
        steps = build_motion_steps("diagonal", 32)
        self.assertTrue(len(steps) > 0)
        self.assertEqual(sum(dx for dx, _ in steps), 0)
        self.assertEqual(sum(dy for _, dy in steps), 0)
        self.assertTrue(any(dx != 0 and dy != 0 for dx, dy in steps))

    def test_vertical_has_zero_horizontal_movement_and_returns_to_origin(self) -> None:
        steps = build_motion_steps("vertical", 32)
        self.assertTrue(len(steps) > 0)
        for dx, _ in steps:
            self.assertEqual(dx, 0)
        self.assertEqual(sum(dy for _, dy in steps), 0)

    def test_zero_distance_returns_empty(self) -> None:
        self.assertEqual(build_motion_steps("diagonal", 0), [])

    def test_large_distance_scales_smoothly_and_returns_to_origin(self) -> None:
        steps = build_motion_steps("diagonal", 160)
        self.assertGreater(len(steps), 16)
        self.assertEqual(sum(dx for dx, _ in steps), 0)
        self.assertEqual(sum(dy for _, dy in steps), 0)

    def test_random_direction_returns_to_origin_and_explores_area(self) -> None:
        rng = random.Random(123)
        s1 = build_motion_steps("random", 350, rng=rng)
        s2 = build_motion_steps("random", 350, rng=rng)
        self.assertGreater(len(s1), 20)
        self.assertEqual(sum(dx for dx, _ in s1), 0)
        self.assertEqual(sum(dy for _, dy in s1), 0)
        self.assertEqual(sum(dx for dx, _ in s2), 0)
        self.assertEqual(sum(dy for _, dy in s2), 0)
        self.assertNotEqual(s1, s2)
        # Verify it moves in both positive and negative x/y directions (multi-waypoint loop)
        self.assertTrue(any(dx > 0 for dx, _ in s1) and any(dx < 0 for dx, _ in s1))
        self.assertTrue(any(dy > 0 for _, dy in s1) and any(dy < 0 for _, dy in s1))


class TestNaturalDrift(unittest.TestCase):
    def test_apply_drift_stays_within_bounds(self) -> None:
        rng = random.Random(42)
        values = [apply_drift(100.0, ratio=0.2, min_value=10.0, rng=rng) for _ in range(50)]
        self.assertTrue(all(80.0 <= v <= 120.0 for v in values))
        self.assertGreater(len(set(values)), 1)


class TestSchedule(unittest.TestCase):
    def test_parse_hhmm(self) -> None:
        self.assertEqual(parse_hhmm("09:00"), 540)
        self.assertEqual(parse_hhmm("17:30"), 1050)
        self.assertIsNone(parse_hhmm("25:00"))
        self.assertIsNone(parse_hhmm("bad"))

    def test_parse_time_12h(self) -> None:
        self.assertEqual(parse_time_12h("12:00 AM"), 0)
        self.assertEqual(parse_time_12h("09:00 AM"), 540)
        self.assertEqual(parse_time_12h("12:00 PM"), 720)
        self.assertEqual(parse_time_12h("05:30 PM"), 1050)
        self.assertIsNone(parse_time_12h("13:00 PM"))
        self.assertIsNone(parse_time_12h("00:30 AM"))

    def test_daytime_and_overnight_schedule(self) -> None:
        self.assertTrue(is_within_schedule(600, "09:00 AM", "05:30 PM"))
        self.assertFalse(is_within_schedule(1200, "09:00 AM", "05:30 PM"))
        self.assertTrue(is_within_schedule(23 * 60, "10:00 PM", "06:00 AM"))
        self.assertTrue(is_within_schedule(3 * 60, "10:00 PM", "06:00 AM"))
        self.assertFalse(is_within_schedule(12 * 60, "10:00 PM", "06:00 AM"))


class TestUpdater(unittest.TestCase):
    def test_parse_version_comparison(self) -> None:
        self.assertGreater(parse_version("v1.1.0"), parse_version("1.0.0"))
        self.assertGreater(parse_version("2.0.0"), parse_version("v1.9.9"))
        self.assertEqual(parse_version("v1.0.0"), parse_version("1.0.0"))


class TestMouseMoverEngine(unittest.TestCase):
    def test_continuous_sweep_executes_and_stops_cleanly(self) -> None:
        backend = FakeMouseBackend(idle_seconds=10.0)
        statuses: list[str] = []
        engine = MouseMoverEngine(
            backend=backend,
            config=MoverConfig(
                direction="diagonal",
                interval_minutes=0,
                distance_px=16,
                auto_pause=True,
                prevent_sleep=True,
                continuous_pause_sec=0.05,
            ),
            on_status=lambda state, _rem, _cnt, _sess: statuses.append(state),
            step_delay_sec=0.0,
        )

        engine.start()
        deadline = time.monotonic() + 1.0
        while engine.move_count < 1 and time.monotonic() < deadline:
            time.sleep(0.01)
        engine.stop()

        self.assertGreaterEqual(engine.move_count, 1)
        self.assertFalse(engine.is_running())
        self.assertEqual(sum(dx for dx, _ in backend.moves), 0)
        self.assertEqual(sum(dy for _, dy in backend.moves), 0)
        self.assertIn("active", statuses)
        self.assertEqual(statuses[-1], "stopped")
        self.assertEqual(backend.keep_awake_history[0], True)
        self.assertEqual(backend.keep_awake_history[-1], False)

    def test_auto_pause_blocks_movement_while_user_is_active(self) -> None:
        backend = FakeMouseBackend()
        statuses: list[str] = []
        engine = MouseMoverEngine(
            backend=backend,
            config=MoverConfig(
                direction="vertical",
                interval_minutes=0,
                distance_px=20,
                auto_pause=True,
                start_grace_sec=0.05,
                user_idle_threshold_sec=0.25,
                continuous_pause_sec=0.08,
            ),
            on_status=lambda state, _rem, _cnt, _sess: statuses.append(state),
            step_delay_sec=0.0,
        )

        # Start, let first sweep finish, then simulate user physically moving mouse
        engine.start()
        time.sleep(0.06)
        count_before_user_move = engine.move_count
        backend.user_move_to(650, 650)
        time.sleep(0.15)
        self.assertEqual(engine.move_count, count_before_user_move)
        self.assertIn("paused_user_active", statuses)

        # After user_idle_threshold_sec (0.25s) with no further user movement, resumes
        deadline = time.monotonic() + 1.0
        while engine.move_count <= count_before_user_move and time.monotonic() < deadline:
            time.sleep(0.02)
        engine.stop()

        self.assertGreater(engine.move_count, count_before_user_move)
        self.assertTrue(all(dx == 0 for dx, _ in backend.moves))
        self.assertEqual(sum(dy for _, dy in backend.moves), 0)

    def test_self_movement_never_triggers_user_active_popup(self) -> None:
        backend = FakeMouseBackend()
        statuses: list[str] = []
        engine = MouseMoverEngine(
            backend=backend,
            config=MoverConfig(
                direction="random",
                interval_minutes=0,
                distance_px=60,
                auto_pause=True,
                start_grace_sec=0.0,
                schedule_enabled=False,
                auto_stop_minutes=0,
                continuous_pause_sec=0.02,
            ),
            on_status=lambda state, _rem, _cnt, _sess: statuses.append(state),
            step_delay_sec=0.0,
        )

        engine.start()
        deadline = time.monotonic() + 1.0
        while engine.move_count < 5 and time.monotonic() < deadline:
            time.sleep(0.01)
        engine.stop()

        self.assertGreaterEqual(engine.move_count, 5)
        self.assertNotIn("paused_user_active", statuses)

    def test_auto_stop_expires_and_disables_keep_awake(self) -> None:
        backend = FakeMouseBackend(idle_seconds=10.0)
        engine = MouseMoverEngine(
            backend=backend,
            config=MoverConfig(
                direction="diagonal",
                interval_minutes=0,
                distance_px=16,
                prevent_sleep=True,
                auto_stop_minutes=1,
                continuous_pause_sec=0.05,
            ),
            step_delay_sec=0.0,
        )

        engine.start()
        # Simulate auto-stop deadline already reached
        engine._auto_stop_deadline = time.monotonic() - 0.1
        deadline = time.monotonic() + 1.0
        while engine.is_running() and time.monotonic() < deadline:
            time.sleep(0.01)

        self.assertFalse(engine.is_running())
        self.assertEqual(backend.keep_awake_history[-1], False)

    def test_start_grace_period_prevents_false_trigger_on_click(self) -> None:
        backend = FakeMouseBackend()
        statuses: list[str] = []
        engine = MouseMoverEngine(
            backend=backend,
            config=MoverConfig(
                direction="diagonal",
                interval_minutes=0,
                distance_px=16,
                auto_pause=True,
                start_grace_sec=0.3,
                continuous_pause_sec=0.05,
            ),
            on_status=lambda state, _rem, _cnt, _sess: statuses.append(state),
            step_delay_sec=0.0,
        )

        engine.start()
        backend.user_move_to(550, 550)
        time.sleep(0.12)
        # During the grace period, movement should not trigger paused_user_active
        self.assertNotIn("paused_user_active", statuses)

        # Once grace expires and user moves mouse again, it must pause
        time.sleep(0.25)
        backend.user_move_to(700, 700)
        time.sleep(0.15)
        engine.stop()
        self.assertIn("paused_user_active", statuses)


class TestHighIntensityStress(unittest.TestCase):
    def test_500_random_sweeps_always_return_to_origin(self) -> None:
        rng = random.Random(2026)
        for dist in range(10, 601, 2):
            for _ in range(2):
                steps = build_motion_steps("random", dist, rng=rng)
                self.assertGreater(len(steps), 0)
                self.assertEqual(sum(dx for dx, _ in steps), 0)
                self.assertEqual(sum(dy for _, dy in steps), 0)

    def test_rapid_start_stop_and_config_churn(self) -> None:
        backend = FakeMouseBackend(idle_seconds=10.0)
        engine = MouseMoverEngine(
            backend=backend,
            config=MoverConfig(direction="diagonal", interval_minutes=0, distance_px=32, continuous_pause_sec=0.02),
            step_delay_sec=0.0,
        )
        directions = ("diagonal", "vertical", "random")
        for i in range(25):
            engine.start()
            engine.update_config(
                MoverConfig(
                    direction=directions[i % 3],
                    interval_minutes=0 if i % 2 == 0 else 1,
                    distance_px=20 + (i * 5),
                    natural_drift=(i % 2 == 1),
                    prevent_sleep=True,
                )
            )
            time.sleep(0.02)
            engine.stop()
            self.assertFalse(engine.is_running())
            self.assertEqual(backend.keep_awake_history[-1], False)


if __name__ == "__main__":
    unittest.main()
