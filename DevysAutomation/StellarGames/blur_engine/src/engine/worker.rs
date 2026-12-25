//! Blur's timing loop (from src-tauri/src/engine/worker.rs, GPL-3.0),
//! without the Tauri window, statistics and stop-zone code.
//! Changed for Stellar Games, December 2026.

use std::sync::atomic::{AtomicI32, AtomicI64, Ordering};
use std::time::{Duration, Instant};

use super::cycle::ClickCyclePlan;
use super::keyboard::send_key_presses;
use super::mouse::{get_button_flags, get_cursor_pos, move_mouse, send_clicks, smooth_move};
use super::rng::SmallRng;
use super::{NtSetTimerResolution, SendResult};
use windows_sys::Win32::UI::Input::KeyboardAndMouse::GetDoubleClickTime;
use windows_sys::Win32::UI::WindowsAndMessaging::SetCursorPos;

/// Stops the run when the caller sets the cancel flag.
#[derive(Clone, Copy)]
pub struct RunControl {
    cancel: *const AtomicI32,
}

impl RunControl {
    pub fn new(cancel: *const AtomicI32) -> Self {
        Self { cancel }
    }

    pub fn is_active(&self) -> bool {
        self.cancel.is_null() || unsafe { (*self.cancel).load(Ordering::SeqCst) } == 0
    }
}

struct TimerResolutionGuard;

impl TimerResolutionGuard {
    fn new() -> Self {
        let mut current = 0u32;
        unsafe { NtSetTimerResolution(10000, 1, &mut current) };
        Self
    }
}

impl Drop for TimerResolutionGuard {
    fn drop(&mut self) {
        let mut current = 0u32;
        unsafe { NtSetTimerResolution(10000, 0, &mut current) };
    }
}

pub struct Config {
    pub interval_secs: f64,
    pub variation: f64,
    pub duty: f64,
    pub limit: i64,
    pub time_limit: f64,
    pub button: i32,
    pub key_code: u16,
    pub double_click: bool,
    pub position: Option<(i32, i32)>,
    pub smooth_move: bool,
}

fn plans_for_cycle(cycle_secs: f64, duty: f64, max_gap_ms: u32) -> (ClickCyclePlan, ClickCyclePlan) {
    let duty = duty.max(0.0);
    let cycle_ms = (cycle_secs * 1000.0).max(1.0) as u32;
    let hold_ms = ((cycle_secs * duty / 100.0 * 1000.0) as u32).min(cycle_ms);
    let press_ms = (cycle_ms as f64 * duty / 200.0) as u32;
    (
        ClickCyclePlan::single(hold_ms),
        ClickCyclePlan::double(press_ms, cycle_ms, max_gap_ms),
    )
}

pub fn sleep_interruptible(
    remaining: Duration,
    control: &RunControl,
    should_abort: &dyn Fn() -> bool,
) {
    let tick = Duration::from_millis(10);
    let start = Instant::now();
    let mut elapsed = start.elapsed();
    while control.is_active() && elapsed < remaining {
        if should_abort() {
            return;
        }
        let left = remaining.saturating_sub(elapsed);
        std::thread::sleep(left.min(tick));
        elapsed = start.elapsed();
    }
}

/// Blur's move can land one pixel short because of rounding, so nudge it.
pub fn move_exactly(x: i32, y: i32) {
    move_mouse(x, y);
    if get_cursor_pos() != (x, y) {
        unsafe { SetCursorPos(x, y) };
    }
}

/// Runs until the limit, the time limit or a cancel. Returns the number of
/// clicks sent, or -1 when Windows refused the input.
pub fn run(config: &Config, control: RunControl, live_count: Option<&AtomicI64>) -> i64 {
    let _timer = TimerResolutionGuard::new();
    let start_time = Instant::now();
    let mut rng = SmallRng::new();
    let cps = 1.0 / config.interval_secs;

    let batch_size: i64 = if !config.double_click && cps > 500.0 {
        3
    } else if !config.double_click && cps >= 50.0 {
        2
    } else {
        1
    };
    let duty = if cps > 500.0 {
        config.duty.min(1.0)
    } else if cps >= 200.0 {
        config.duty.min(30.0)
    } else if cps >= 100.0 {
        config.duty.min(70.0)
    } else if cps >= 50.0 {
        config.duty.min(98.0)
    } else {
        config.duty
    };
    let (down, up) = get_button_flags(config.button);
    let max_gap_ms = ((unsafe { GetDoubleClickTime() } as f64) * 0.9).floor() as u32;

    if let Some((x, y)) = config.position {
        if config.smooth_move {
            let (cx, cy) = get_cursor_pos();
            smooth_move(cx, cy, x, y, 120, &mut rng);
        }
        move_exactly(x, y);
        // Games read the cursor position once a frame, so give them one.
        std::thread::sleep(Duration::from_millis(12));
    }

    let should_abort =
        || config.time_limit > 0.0 && start_time.elapsed().as_secs_f64() >= config.time_limit;
    let mut count: i64 = 0;
    let mut next_batch_time = Instant::now();

    while control.is_active() && !should_abort() {
        let remaining = if config.limit > 0 { config.limit - count } else { i64::MAX };
        if remaining <= 0 {
            break;
        }
        let cycle_secs = if config.variation > 0.0 {
            rng.next_gaussian(
                config.interval_secs,
                config.interval_secs * config.variation / 100.0,
            )
        } else {
            config.interval_secs
        }
        .max(0.001);
        let (single, double) = plans_for_cycle(cycle_secs, duty, max_gap_ms);

        // A double click counts as two clicks. A last odd click is sent alone.
        let use_double = config.double_click && remaining >= 2;
        let cycles = if use_double { 1 } else { batch_size.min(remaining) };
        let clicks = if use_double { 2 } else { cycles };

        let batch = Duration::try_from_secs_f64(cycle_secs * cycles as f64)
            .unwrap_or(Duration::from_secs(1));
        next_batch_time += batch;
        if Instant::now().saturating_duration_since(next_batch_time) > batch {
            next_batch_time = Instant::now();
        }

        let plan = if use_double { double } else { single };
        let sent = if config.key_code > 0 {
            send_key_presses(config.key_code, cycles as usize, false, plan, &control, &should_abort)
        } else {
            send_clicks(down, up, cycles as usize, plan, &control, &should_abort)
        };
        if sent == SendResult::Blocked {
            return -1;
        }

        count += clicks;
        if let Some(live) = live_count {
            live.store(count, Ordering::Relaxed);
        }
        if config.limit > 0 && count >= config.limit {
            break; // no need to wait out the last cycle
        }
        let wait = next_batch_time.saturating_duration_since(Instant::now());
        if wait > Duration::ZERO {
            sleep_interruptible(wait, &control, &should_abort);
        }
    }
    count
}
