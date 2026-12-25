//! C interface to Blur Auto Clicker's engine, used by Stellar Games.
#![cfg(windows)]

mod engine;

/// Blur's own app uses this to tell its clicks from yours. Stellar Games marks
/// its input with AUTOCLICKER_EXTRA_INFO instead, so there is nothing to do.
mod hotkeys {
    pub fn note_injected_key(_vk: i32) {}
}

use engine::{mouse, worker};
use std::sync::atomic::{AtomicI32, AtomicI64};

#[repr(C)]
pub struct BlurJob {
    pub cps: f64,
    pub variation: f64,
    pub duty: f64,
    pub time_limit: f64,
    pub limit: i64,
    pub x: i32,
    pub y: i32,
    pub has_position: i32,
    /// 1 left, 2 right, 3 middle
    pub button: i32,
    /// Windows virtual key code. When set, the key is pressed instead.
    pub key_code: i32,
    pub double_click: i32,
    pub smooth_move: i32,
}

/// Blocks until the job is done or `*cancel` is not zero.
///
/// # Safety
/// `job` must be valid. `cancel` and `live_count` must be valid or null.
#[no_mangle]
pub unsafe extern "C" fn blur_run(
    job: *const BlurJob,
    cancel: *const AtomicI32,
    live_count: *const AtomicI64,
) -> i64 {
    let Some(job) = job.as_ref() else { return 0 };
    let cps = if job.cps.is_finite() { job.cps.clamp(0.001, 1000.0) } else { 10.0 };
    let config = worker::Config {
        interval_secs: 1.0 / cps,
        variation: job.variation.clamp(0.0, 100.0),
        duty: job.duty.clamp(0.0, 100.0),
        limit: job.limit.max(0),
        time_limit: job.time_limit.max(0.0),
        button: job.button,
        key_code: job.key_code.clamp(0, 255) as u16,
        double_click: job.double_click != 0,
        position: (job.has_position != 0).then_some((job.x, job.y)),
        smooth_move: job.smooth_move != 0,
    };
    worker::run(&config, worker::RunControl::new(cancel), live_count.as_ref())
}

#[no_mangle]
pub extern "C" fn blur_move(x: i32, y: i32) {
    worker::move_exactly(x, y);
}

/// Press (`down` = 1) or release (`down` = 0) a mouse button.
#[no_mangle]
pub extern "C" fn blur_button(button: i32, down: i32) -> i32 {
    let (press, release) = mouse::get_button_flags(button);
    mouse::send_mouse_event(if down != 0 { press } else { release }) as i32
}
