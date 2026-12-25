pub mod cycle;
#[allow(dead_code)]
pub mod keyboard;
#[allow(dead_code)]
pub mod mouse;
pub mod rng;
pub mod worker;

pub const AUTOCLICKER_EXTRA_INFO: usize = 0x800D_A5A5;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SendResult {
    Sent,
    Blocked,
}

impl SendResult {
    #[inline]
    pub fn is_blocked(self) -> bool {
        matches!(self, SendResult::Blocked)
    }
}

#[link(name = "ntdll")]
extern "system" {
    pub fn NtSetTimerResolution(desired: u32, set: u8, current: *mut u32) -> u32;
}
