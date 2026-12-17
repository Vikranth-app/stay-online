"""Core mouse movement engine with diagonal/vertical sweeps, natural drift, auto-stop, and sleep prevention."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import math
import random
import threading
import time
from typing import Callable, Literal

from stay_online.win_input import MouseBackend

Direction = Literal["diagonal", "vertical", "random"]
EngineState = Literal["stopped", "active", "paused_user_active", "scheduled_wait"]


@dataclass(frozen=True)
class MoverConfig:
    """Configuration for the mouse mover engine."""

    direction: Direction = "diagonal"
    interval_minutes: int = 0  # 0 = Continuous, >= 1 = Interval in minutes
    distance_px: int = 32
    auto_pause: bool = True
    natural_drift: bool = False
    prevent_sleep: bool = True
    auto_stop_minutes: int = 0  # 0 = Unlimited
    schedule_enabled: bool = False
    schedule_start: str = "09:00 AM"
    schedule_end: str = "05:30 PM"
    start_grace_sec: float = 1.5
    user_idle_threshold_sec: float = 5.0
    continuous_pause_sec: float = 3.0


def parse_time_12h(value: str) -> int | None:
    """Parse 12-hour 'HH:MM AM/PM' (or 24h 'HH:MM') into minutes since midnight."""
    raw = value.strip().upper()
    if raw.endswith("AM") or raw.endswith("PM"):
        meridiem = raw[-2:]
        time_part = raw[:-2].strip()
        parts = time_part.split(":")
        if len(parts) != 2:
            return None
        try:
            hour = int(parts[0])
            minute = int(parts[1])
        except ValueError:
            return None
        if not (1 <= hour <= 12 and 0 <= minute <= 59):
            return None
        if hour == 12:
            hour = 0
        if meridiem == "PM":
            hour += 12
        return hour * 60 + minute
    return parse_hhmm(raw)


def parse_hhmm(value: str) -> int | None:
    """Parse 'HH:MM' (24-hour) into minutes since midnight, or None if invalid."""
    parts = value.strip().split(":")
    if len(parts) != 2:
        return None
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return hour * 60 + minute


def is_within_schedule(now_minutes: int, start_str: str, end_str: str) -> bool:
    """Return True if `now_minutes` (0..1439) falls within [start, end)."""
    start = parse_time_12h(start_str)
    end = parse_time_12h(end_str)
    if start is None or end is None or start == end:
        return True
    if start < end:
        return start <= now_minutes < end
    return now_minutes >= start or now_minutes < end


def apply_drift(
    base_value: float,
    ratio: float = 0.2,
    min_value: float = 1.0,
    rng: random.Random | None = None,
) -> float:
    """Apply a symmetric +/- `ratio` random variation around `base_value`."""
    generator = rng or random
    factor = 1.0 + generator.uniform(-ratio, ratio)
    return max(min_value, base_value * factor)


def _interpolate_segment(
    start_x: int,
    start_y: int,
    end_x: int,
    end_y: int,
    steps: int,
) -> list[tuple[int, int]]:
    """Interpolate integer (dx, dy) micro-steps from start to end."""
    out: list[tuple[int, int]] = []
    acc_x, acc_y = start_x, start_y
    for i in range(1, steps + 1):
        t = i / steps
        tx = int(round(start_x + (end_x - start_x) * t))
        ty = int(round(start_y + (end_y - start_y) * t))
        dx, dy = tx - acc_x, ty - acc_y
        acc_x, acc_y = tx, ty
        if dx != 0 or dy != 0:
            out.append((dx, dy))
    return out


def build_motion_steps(
    direction: Direction,
    distance_px: int,
    num_steps: int | None = None,
    rng: random.Random | None = None,
) -> list[tuple[int, int]]:
    """Build a smooth back-and-forth list of (dx, dy) relative steps with zero net displacement."""
    if distance_px <= 0:
        return []
    if num_steps is None:
        num_steps = max(8, min(60, distance_px // 5))
    if num_steps <= 0:
        return []

    base, rem = divmod(distance_px, num_steps)
    forward_magnitudes = [base + (1 if i < rem else 0) for i in range(num_steps)]
    forward_magnitudes = [m for m in forward_magnitudes if m > 0]

    if direction == "vertical":
        forward = [(0, m) for m in forward_magnitudes]
        backward = [(0, -m) for m in reversed(forward_magnitudes)]
        return forward + backward
    if direction == "diagonal":
        forward = [(m, m) for m in forward_magnitudes]
        backward = [(-m, -m) for m in reversed(forward_magnitudes)]
        return forward + backward
    if direction == "random":
        generator = rng or random
        # Multi-waypoint closed random loop that explores the movement area and returns to (0, 0)
        num_waypoints = 3
        base_angle = generator.uniform(0.0, 2.0 * math.pi)
        waypoints: list[tuple[int, int]] = [(0, 0)]
        for idx in range(num_waypoints):
            angle = base_angle + idx * (2.0 * math.pi / num_waypoints) + generator.uniform(-0.6, 0.6)
            radius = distance_px * generator.uniform(0.6, 1.0)
            wx = int(round(radius * math.cos(angle)))
            wy = int(round(radius * math.sin(angle)))
            if wx == 0 and wy == 0:
                wx = max(1, distance_px // 2)
            waypoints.append((wx, wy))
        waypoints.append((0, 0))

        seg_steps = max(5, num_steps // 2)
        all_steps: list[tuple[int, int]] = []
        for i in range(len(waypoints) - 1):
            sx, sy = waypoints[i]
            ex, ey = waypoints[i + 1]
            all_steps.extend(_interpolate_segment(sx, sy, ex, ey, seg_steps))

        if not all_steps:
            return [(1, 0), (-1, 0)]
        return all_steps
    raise ValueError(f"Unsupported direction: {direction!r}")


StatusCallback = Callable[[EngineState, float | None, int, float | None], None]


class MouseMoverEngine:
    """Background engine that executes click-free mouse sweeps on schedule."""

    def __init__(
        self,
        backend: MouseBackend,
        config: MoverConfig | None = None,
        on_status: StatusCallback | None = None,
        step_delay_sec: float = 0.015,
    ) -> None:
        self._backend = backend
        self._config = config or MoverConfig()
        self._on_status = on_status
        self._step_delay_sec = step_delay_sec

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._move_count = 0
        self._auto_stop_deadline: float | None = None
        self._start_grace_until: float = 0.0
        self._expected_pos: tuple[int, int] = (0, 0)
        self._last_user_move_time: float = 0.0

    @property
    def config(self) -> MoverConfig:
        with self._lock:
            return self._config

    @property
    def move_count(self) -> int:
        with self._lock:
            return self._move_count

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def update_config(self, config: MoverConfig) -> None:
        """Update engine configuration and wake the worker loop immediately."""
        with self._lock:
            prev_auto_stop = self._config.auto_stop_minutes
            self._config = config
            if self.is_running():
                if config.auto_stop_minutes != prev_auto_stop:
                    self._auto_stop_deadline = (
                        time.monotonic() + config.auto_stop_minutes * 60.0
                        if config.auto_stop_minutes > 0
                        else None
                    )
                self._backend.set_keep_awake(config.prevent_sleep)
        self._wake_event.set()

    def start(self) -> None:
        """Start the background mover thread."""
        if self.is_running():
            return
        cfg = self.config
        self._stop_event.clear()
        self._wake_event.clear()
        self._start_grace_until = time.monotonic() + cfg.start_grace_sec
        self._expected_pos = self._backend.get_cursor_pos()
        self._last_user_move_time = 0.0
        self._auto_stop_deadline = (
            time.monotonic() + cfg.auto_stop_minutes * 60.0
            if cfg.auto_stop_minutes > 0
            else None
        )
        self._backend.set_keep_awake(cfg.prevent_sleep)
        self._thread = threading.Thread(
            target=self._run_loop,
            name="StayOnlineMoverThread",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        """Stop the background mover thread cleanly."""
        self._stop_event.set()
        self._wake_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None
        self._backend.set_keep_awake(False)
        self._emit_status("stopped", None)

    def perform_sweep(self, direction: Direction, distance_px: int) -> bool:
        """Execute one back-and-forth sweep. Returns False if interrupted by stop."""
        steps = build_motion_steps(direction, distance_px)
        for dx, dy in steps:
            if self._stop_event.is_set():
                return False
            self._backend.move_relative(dx, dy)
            if self._step_delay_sec > 0:
                if self._stop_event.wait(self._step_delay_sec):
                    return False
        with self._lock:
            self._move_count += 1
            self._expected_pos = self._backend.get_cursor_pos()
        return True

    def _session_remaining_sec(self) -> float | None:
        with self._lock:
            deadline = self._auto_stop_deadline
        if deadline is None:
            return None
        return max(0.0, deadline - time.monotonic())

    def _auto_stop_expired(self) -> bool:
        rem = self._session_remaining_sec()
        return rem is not None and rem <= 0.0

    def _emit_status(self, state: EngineState, remaining_sec: float | None) -> None:
        if self._on_status is not None:
            self._on_status(
                state,
                remaining_sec,
                self.move_count,
                self._session_remaining_sec(),
            )

    def _is_user_active(self, cfg: MoverConfig) -> bool:
        if not cfg.auto_pause:
            return False
        now = time.monotonic()
        if now < self._start_grace_until:
            self._expected_pos = self._backend.get_cursor_pos()
            return False
        cx, cy = self._backend.get_cursor_pos()
        ex, ey = self._expected_pos
        if abs(cx - ex) > 3 or abs(cy - ey) > 3:
            self._expected_pos = (cx, cy)
            self._last_user_move_time = now
            return True
        if self._last_user_move_time > 0.0:
            return (now - self._last_user_move_time) < cfg.user_idle_threshold_sec
        return False

    def _wait_interruptible(self, seconds: float) -> bool:
        """Wait up to `seconds`, returning True if woken or stopped early."""
        woken = self._wake_event.wait(timeout=max(0.0, seconds))
        if woken:
            self._wake_event.clear()
        return self._stop_event.is_set() or woken

    def _effective_distance(self, cfg: MoverConfig) -> int:
        if not cfg.natural_drift:
            return cfg.distance_px
        return int(round(apply_drift(float(cfg.distance_px), ratio=0.2, min_value=8.0)))

    def _is_schedule_active(self, cfg: MoverConfig) -> bool:
        if not cfg.schedule_enabled:
            return True
        now = datetime.now()
        now_minutes = now.hour * 60 + now.minute
        return is_within_schedule(now_minutes, cfg.schedule_start, cfg.schedule_end)

    def _run_loop(self) -> None:
        try:
            while not self._stop_event.is_set():
                if self._auto_stop_expired():
                    self._stop_event.set()
                    break

                cfg = self.config
                if not self._is_schedule_active(cfg):
                    self._backend.set_keep_awake(False)
                    self._emit_status("scheduled_wait", None)
                    self._wait_interruptible(2.0)
                    continue

                self._backend.set_keep_awake(cfg.prevent_sleep)
                if cfg.interval_minutes <= 0:
                    self._run_continuous_cycle(cfg)
                else:
                    self._run_interval_cycle(cfg)
        finally:
            self._backend.set_keep_awake(False)
            self._emit_status("stopped", None)

    def _run_continuous_cycle(self, cfg: MoverConfig) -> None:
        if self._is_user_active(cfg):
            self._emit_status("paused_user_active", None)
            self._wait_interruptible(0.5)
            return

        self._emit_status("active", 0.0)
        if not self.perform_sweep(cfg.direction, self._effective_distance(cfg)):
            return

        remaining = (
            apply_drift(cfg.continuous_pause_sec, ratio=0.2, min_value=1.0)
            if cfg.natural_drift
            else cfg.continuous_pause_sec
        )
        while remaining > 0 and not self._stop_event.is_set():
            if self._auto_stop_expired():
                self._stop_event.set()
                return
            if self._is_user_active(self.config):
                self._emit_status("paused_user_active", None)
                if self._wait_interruptible(0.5):
                    return
                continue
            self._emit_status("active", remaining)
            step = min(0.5, remaining)
            if self._wait_interruptible(step):
                return
            remaining -= step

    def _run_interval_cycle(self, cfg: MoverConfig) -> None:
        base_interval = cfg.interval_minutes * 60.0
        target_interval = (
            apply_drift(base_interval, ratio=0.2, min_value=10.0)
            if cfg.natural_drift
            else base_interval
        )
        deadline = time.monotonic() + target_interval

        while not self._stop_event.is_set():
            if self._auto_stop_expired():
                self._stop_event.set()
                return

            current_cfg = self.config
            if current_cfg.interval_minutes != cfg.interval_minutes:
                return

            remaining = max(0.0, deadline - time.monotonic())
            if remaining <= 0:
                if self._is_user_active(current_cfg):
                    self._emit_status("paused_user_active", 0.0)
                    if self._wait_interruptible(0.5):
                        return
                    continue
                self._emit_status("active", 0.0)
                self.perform_sweep(
                    current_cfg.direction,
                    self._effective_distance(current_cfg),
                )
                return

            if self._is_user_active(current_cfg):
                self._emit_status("paused_user_active", remaining)
            else:
                self._emit_status("active", remaining)

            if self._wait_interruptible(min(1.0, remaining)):
                if self._stop_event.is_set():
                    return
                if self.config.interval_minutes != cfg.interval_minutes:
                    return
