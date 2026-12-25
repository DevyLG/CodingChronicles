# blur_engine

This is the click engine from [Blur Auto Clicker](https://github.com/Blur009/Blur-AutoClicker)
by Blur009, v3.10.3 (commit c1e2e312), licensed under GPL-3.0.

- `src/engine/cycle.rs`, `mouse.rs`, `keyboard.rs` and `rng.rs` are copied unchanged.
- `src/engine/worker.rs` is Blur's timing loop with the app window, stats and
  stop-zone code taken out, so other programs can call it.
- `src/lib.rs` is new. It exposes the engine as a DLL.

To rebuild on Windows: install Rust, run `cargo build --release` here, then copy
`target/release/blur_engine.dll` into `../stellar/bin/`.
