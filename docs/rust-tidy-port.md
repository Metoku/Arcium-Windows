# Rust Tidy candidate

The Rust library plans groups when a user presses Tidy. Chromium still resolves each site, checks whether tabs belong to the active Space, protects persistent and split tabs, and rechecks tab identities before moving them. Recently active tabs now exit the optional cleanup scan before it asks Chromium for page state. Automatic cleanup defaults to Off.

Rune defines the minimum group size in `tools/tidy-policy/tidy.rn`. The developer tool evaluates the rule and emits a Rust constant. The browser links the Rust library directly. Editing the rule requires regenerating the constant and rebuilding. In the repository root, run:

```sh
cargo run --locked --manifest-path tools/tidy-policy/Cargo.toml -- --write
cargo run --locked --manifest-path tools/tidy-policy/Cargo.toml -- --check
cargo test --release --locked --manifest-path native/tidy/Cargo.toml
```

## Existing Windows candidate on Chromium 156

This branch is based on sidebar-tab-tools commit `bf892e31554dabdca8859bf7acdfc801215ce68c`. Fresh release-candidate preparation applies the Rust integration after the sidebar. For an already prepared checkout with that sidebar applied, close the candidate browser and run from its repository root:

```powershell
python -m scripts.apply_windows_arc_workflow --feature rust-tidy --apply
if ($LASTEXITCODE -eq 0) { .\scripts\local_windows_resume.ps1 -Mode resume -Jobs 8 }
```

Use `--feature rust-tidy --revert` to restore the original planner before replacing the underlying sidebar patch. Use the existing output directory for this same-engine comparison.

## Measurements

The Linux C++ harness calls the real Rust bridge and the former C++ grouping function on identical site keys. It checks the group order and every original tab index for 24 combinations of tab count and site diversity. It includes the cost of packing site keys. It excludes URL resolution, UI updates, render processes and page loading.

At 1,000 input tabs in eleven local runs, median times in microseconds were:

| Possible sites | Former C++ | Rust |
| ---: | ---: | ---: |
| 1 | 8.5 | 9.4 |
| 8 | 14.4 | 23.5 |
| 97 | 36.1 | 43.4 |
| 1,000 | 107.7 | 47.0 |

The benefit varies with the workload. To reproduce on Linux:

```sh
cargo build --release --locked --manifest-path native/tidy/Cargo.toml --target-dir work/tidy-target
c++ -O2 -std=c++20 -Iwork/tidy-target/cxxbridge tests/perf/tidy_comparison.cc work/tidy-target/release/libarcium_tidy.a -ldl -lpthread -lm -o work/tidy-benchmark
./work/tidy-benchmark
```

For a whole-browser comparison on Windows, use comparable builds on the same Chromium version, new profiles, identical tabs and extensions, and the same memory-saver settings. Measure browser process-tree private memory and idle CPU after the same settling time. Compare tab switching separately from Tidy latency. A native Windows build, interactive acceptance and whole-browser measurements are pending.

## Chromium 158 migration

The separate patch set under `patches/chromium-158` targets Chromium 158.0.8127.88 with Helium core `899843543084fa1511da1cfaae0e1b944daebaca` and Arcium features from `ea530f4818599a12754b77daaea8e593feb0b443`. It contains the updated test build guards, temporary tabs and Peek. Run the check from the repository root against clean checkouts of those commits:

```sh
python -m scripts.replay_chromium_158 --helium <helium-core> --arcium <arcium-core>
```

To reproduce the next conflict, append `--through arcium-spaces.patch`. The 158 patch set is an engineering preview. The release pin is 156.0.8078.47. The complete shared and Windows series must be reconciled before a native 158 build can test Spaces, Pins, Peek, extensions and session restore together.
