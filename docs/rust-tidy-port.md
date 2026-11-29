# Rust Tidy candidate

The Windows interface uses Chromium Views, and Blink renders web pages. This branch has no GPUI integration.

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

The separate patch set under `patches/chromium-158` targets Chromium 158.0.8127.88. Helium for Windows commit `292ebd0ea2f2963ec5bcc9853cc9e60250b659db` pins Helium core `899843543084fa1511da1cfaae0e1b944daebaca`. The Arcium feature series comes from `ea530f4818599a12754b77daaea8e593feb0b443`.

The first six Arcium patches replay through Spaces and Arc sidebar import. The importer calls Helium’s deferred-tab API for imported URLs. The browser test checks that a background tab imported from a nested folder still has navigation pending. It also checks that importing the snapshot twice preserves an unrelated tab and yields the same imported tab counts. Spaces session handling saves Helium pin metadata for pinned tabs and Arcium import identity for tabs carrying that identity.

Run the source check against clean checkouts at the three pinned commits:

```sh
python -m scripts.replay_chromium_158 --helium <helium-core> --arcium <arcium-core> --windows <helium-windows>
```

This replays patch sections on files touched by the selected Arcium features, including any overlapping Helium Windows sections. Native compilation and the browser test are pending. Once the full Windows tree builds, run the `ArciumArcImportBrowserTest.ImportsNestedFoldersAsTabsWithoutPins` browser test before measuring resources saved by deferred loading.

The first Pins checkpoint covers 20 source files. They adapt drag decisions, drop previews, and the drag controller to Chromium 158’s vertical tab layout. The original layout file has separate horizontal and vertical implementations in this release. Regular pinned-tab drags use Helium’s native layout. A Space conversion reserves a gap at the intended drop row.

The 18 C++ drag decision tests passed on Linux. A separate host check ran the migrated vertical layout calculation against 11 cases with stand-ins for Views children. This covers row geometry. Rendering and pointer input still need a Windows browser build. The GN test target is `//chrome/browser/ui/helium:arcium_pin_drag_tests`.

The default replay also checks Pin storage and Space startup. On startup the service reads saved Pin trees, including collapsed folders. It upgrades valid legacy Arc sidebar records to Space-qualified IDs. It clones and writes the Space list only after a legacy tree validates. Regular profiles with current records skip the rewrite. Moving a row now retains the destination folder ID across removal of the row from the tree, including when a caller borrowed that ID from a sibling.

The standalone GN target `//chrome/browser/ui/helium:arcium_pin_model_tests` covers the Pin codec, lifecycle, and sidebar row projection. A Linux host harness ran 40 C++ tests with lightweight substitutes for Chromium’s value, URL, and string-conversion types. The site-navigation policy test requires Chromium’s site and URL implementations. A full Chromium-linked test run and persistence across a Windows restart are pending.

The third Pins checkpoint covers session restore and startup. A native Helium pin retains its shared identity, while an Arcium Space Pin is matched by its saved item identity. Background pins and fresh Arc imports wait for activation before loading. After a crash, an existing launch URL or a New Tab stays in the foreground. Private windows do not inherit these pins.

Local C++ checks used the migrated restore, codec and startup functions with stand-ins for browser services. They passed 10 restore and import scenarios, 7 snapshot checks and 12 startup and recovery checks. The Chromium tests for startup policy and the pinned-tab codec still need a native run.

The fourth checkpoint ports the tab collections and right-click menu. Native Helium pins retain Chromium's pin and unpin behavior. Eligible tabs can become Space Pins or Favorites. Moving or closing the last tab in a saved folder preserves the folder. The isolated C++ checks exercise nested folders, pinned-tab ordering and menu selection with substitutes for tab storage and browser services. The native `TabStripModelTest` cases in the patch still need a Chromium build.

The fifth checkpoint connects the persistent sidebar rows, folder views, Pin tab codec and anchored navigation throttle to the Chromium 158 desktop build targets. It also updates the Space startup path to take a `BrowserWindowInterface`. The Space service unit test is registered only by the full feature replay, which supplies its source. Source replay and GN file parsing have passed. The Windows binary and native tests are pending.

Use `--through arcium-pins-drag.patch` to stop after drag handling. Pass `--through arcium-pins.patch` to check the full Pins feature. That check combines the migrated sections with every remaining upstream section. It reports conflicts in 10 files, including the Space service, tab-strip views and an Android tab-model adapter. The Windows release still uses 156.0.8078.47.
