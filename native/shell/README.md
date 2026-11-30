# Arcium GPUI shell prototype

This standalone Windows prototype draws its sidebar and address bar with GPUI. Rust owns the Space, tab and pin state. At startup the shell compiles its bundled Rune script. Each press of **Clear background tabs** runs the script and applies its choices within the selected Space. The selected tab and pinned tabs survive. Script errors leave the Space intact.

## Try it on Windows

Use stable Rust with the x64 MSVC toolchain, Visual Studio C++ Build Tools and the Windows SDK. From the repository root in PowerShell:

```powershell
cargo +stable run --release --locked --manifest-path .\native\shell\Cargo.toml
```

If GPUI cannot locate the shader compiler, set `$env:GPUI_FXC_PATH` to the full path to your SDK's `x64\fxc.exe` and rerun the command.

On Windows, type a web address and press Enter or click **Go**. The shell uses the installed Microsoft Edge WebView2 Runtime. A tab gets its own live page on first navigation. Switching tabs or Spaces hides it and preserves its document and form state. Clear releases the web views of closed tabs.

In Personal, pin the first tab and create two more. Switch to Work, create a tab, then switch back to Personal and click **Clear background tabs**. Personal keeps the pinned tab and the selected tab. Work keeps both of its tabs.

The tab list starts fresh on launch. WebView2 stores site data for both Spaces in the dedicated `%LOCALAPPDATA%\Arcium GPUI\WebView2` folder. The prototype does not open your Arcium, Arc or Helium profiles. Browser extensions, profile import, pop-up windows and downloads are outside this build. Run the released browser for daily browsing. Resource usage of the shell alone cannot establish how much memory a complete browser would use.

## Verify

```powershell
cargo +stable test --locked --no-default-features --lib --manifest-path .\native\shell\Cargo.toml
```

The **GPUI shell on Windows** workflow runs the model and Rune tests, builds the release executable and launches a standalone copy with GPUI’s shader sources hidden. It uploads that copy after the shell window opens and closes cleanly. Distribute the release build so GPUI embeds its compiled Windows shaders.
