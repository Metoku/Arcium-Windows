use super::{Shell, button};
use gpui::{Context, IntoElement, PathPromptOptions, Window, div, prelude::*, px};
use std::path::PathBuf;
use webview2_com::{
    BrowserExtensionRemoveCompletedHandler, Microsoft::Web::WebView2::Win32::*,
    ProfileAddBrowserExtensionCompletedHandler, ProfileGetBrowserExtensionsCompletedHandler,
    take_pwstr,
};
use windows_core::{HSTRING, Interface, PWSTR};
use wry::WebViewExtWindows;

#[derive(Default)]
pub(super) struct Manager {
    pub(super) open: bool,
    busy: bool,
    message: String,
    installed: Vec<(String, ICoreWebView2BrowserExtension)>,
}

enum Action {
    List,
    Install(PathBuf),
    Remove(ICoreWebView2BrowserExtension),
}

async fn run(
    profile: ICoreWebView2Profile7,
    action: Action,
) -> Result<Vec<(String, ICoreWebView2BrowserExtension)>, String> {
    let (send, done) = async_channel::bounded(1);
    // All COM calls and callbacks run on the window thread. Yield to its
    // message loop while waiting for completion.
    match action {
        Action::Install(path) => {
            let handler =
                ProfileAddBrowserExtensionCompletedHandler::create(Box::new(move |result, _| {
                    let _ = send.try_send(result);
                    Ok(())
                }));
            unsafe { profile.AddBrowserExtension(&HSTRING::from(path.as_path()), &handler) }
        }
        Action::Remove(ext) => {
            let handler = BrowserExtensionRemoveCompletedHandler::create(Box::new(move |result| {
                let _ = send.try_send(result);
                Ok(())
            }));
            unsafe { ext.Remove(&handler) }
        }
        Action::List => {
            let _ = send.try_send(Ok(()));
            Ok(())
        }
    }
    .map_err(|e| e.to_string())?;
    done.recv()
        .await
        .map_err(|e| e.to_string())?
        .map_err(|e| e.to_string())?;

    let (send, done) = async_channel::bounded(1);
    let handler =
        ProfileGetBrowserExtensionsCompletedHandler::create(Box::new(move |status, list| {
            let result = status.and_then(|_| {
                let list = list.ok_or_else(windows_core::Error::empty)?;
                let mut count = 0;
                let mut rows = Vec::new();
                unsafe {
                    list.Count(&mut count)?;
                    for index in 0..count {
                        let extension = list.GetValueAtIndex(index)?;
                        let mut name = PWSTR::null();
                        extension.Name(&mut name)?;
                        rows.push((take_pwstr(name), extension));
                    }
                }
                Ok(rows)
            });
            let _ = send.try_send(result);
            Ok(())
        }));
    unsafe { profile.GetBrowserExtensions(&handler) }.map_err(|e| e.to_string())?;
    done.recv()
        .await
        .map_err(|e| e.to_string())?
        .map_err(|e| e.to_string())
}

impl Shell {
    pub(super) fn toggle_extensions(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        self.web.extensions.open = !self.web.extensions.open;
        if self.web.extensions.open {
            self.extension_action(Action::List, window, cx);
        }
        cx.notify();
    }

    fn extension_action(&mut self, action: Action, window: &mut Window, cx: &mut Context<Self>) {
        let manager = &mut self.web.extensions;
        if manager.busy {
            return;
        }
        let Some(page) = self.web.pages.values().next() else {
            manager.message = "Open a website to start the extension profile.".into();
            cx.notify();
            return;
        };
        let profile = unsafe {
            page.view
                .webview()
                .cast::<ICoreWebView2_13>()
                .and_then(|v| v.Profile())
                .and_then(|v| v.cast::<ICoreWebView2Profile7>())
        };
        let Ok(profile) = profile else {
            manager.message = "Update Microsoft Edge WebView2 Runtime to manage extensions.".into();
            cx.notify();
            return;
        };
        let success = match &action {
            Action::List => "",
            Action::Install(_) => "Installed. Reload open pages to use the extension.",
            Action::Remove(_) => "Removed. Reload open pages to clear its changes.",
        };
        manager.busy = true;
        manager.message = "Loading extensions…".into();
        cx.notify();
        cx.spawn_in(window, async move |shell, cx| {
            let result = run(profile, action).await;
            let _ = shell.update_in(cx, |shell, _, cx| {
                let manager = &mut shell.web.extensions;
                manager.busy = false;
                match result {
                    Ok(rows) => {
                        manager.installed = rows;
                        manager.message = success.into();
                    }
                    Err(error) => manager.message = format!("Extension operation failed: {error}"),
                }
                cx.notify();
            });
        })
        .detach();
    }

    fn pick_extension(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        let paths = cx.prompt_for_paths(PathPromptOptions {
            files: false,
            directories: true,
            multiple: false,
            prompt: Some("Load extension".into()),
        });
        cx.spawn_in(window, async move |shell, cx| {
            let selection = paths.await;
            let _ = shell.update_in(cx, |shell, window, cx| {
                match selection {
                    Ok(Ok(Some(paths))) => {
                        if let Some(path) = paths.into_iter().next() {
                            if path.join("manifest.json").is_file() {
                                shell.extension_action(Action::Install(path), window, cx);
                            } else {
                                shell.web.extensions.message =
                                    "Choose the folder containing manifest.json.".into();
                            }
                        }
                    }
                    Ok(Ok(None)) => (),
                    _ => shell.web.extensions.message = "Could not open the folder picker.".into(),
                }
                cx.notify();
            });
        })
        .detach();
    }

    pub(super) fn extension_panel(&self, cx: &mut Context<Self>) -> impl IntoElement + use<> {
        let manager = &self.web.extensions;
        let mut panel = div()
            .id("extension-list")
            .flex()
            .flex_col()
            .flex_shrink_0()
            .max_h(px(190.))
            .overflow_y_scroll()
            .px_3();
        if !manager.busy && !self.web.pages.is_empty() {
            panel = panel.child(
                button("load-extension", "Load unpacked folder", false)
                    .on_click(cx.listener(|s, _, w, cx| s.pick_extension(w, cx))),
            );
        }
        for (i, (name, extension)) in manager.installed.iter().enumerate() {
            if manager.busy {
                panel = panel.child(name.clone());
            } else {
                let ext = extension.clone();
                panel = panel.child(
                    button(("remove-extension", i), format!("Remove {name}"), false)
                        .w_full()
                        .on_click(cx.listener(move |s, _, w, cx| {
                            s.extension_action(Action::Remove(ext.clone()), w, cx)
                        })),
                );
            }
        }
        panel.child(manager.message.clone())
    }
}
