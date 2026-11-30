use super::{Shell, button};
use arcium_shell::web_address;
use gpui::{
    AppContext, Bounds, Context, Entity, IntoElement, ParentElement, Pixels,
    StatefulInteractiveElement, Styled, Window, canvas, div,
};
use gpui_component::input::{Input, InputEvent, InputState};
use raw_window_handle::{HasWindowHandle, RawWindowHandle, WindowHandle};
use std::{cell::Cell, collections::HashMap, path::PathBuf};
use wry::{
    NewWindowResponse, Rect, WebContext, WebView, WebViewBuilder, WebViewBuilderExtWindows,
    WebViewExtWindows,
    dpi::{LogicalPosition, LogicalSize},
};

mod extensions;

type Key = (usize, usize);

struct Page {
    view: WebView,
    last_bounds: Cell<Option<(Bounds<Pixels>, f32)>>,
    location: String,
}

pub(super) struct Pages {
    input: Entity<InputState>,
    pages: HashMap<Key, Page>,
    pending: HashMap<Key, url::Url>,
    create: async_channel::Sender<Key>,
    extensions: extensions::Manager,
}

impl Pages {
    pub(super) fn new(window: &mut Window, cx: &mut Context<Shell>) -> Self {
        let input = cx.new(|cx| InputState::new(window, cx).placeholder("Enter a website address"));
        cx.subscribe_in(&input, window, |shell, _, event, window, cx| {
            if matches!(event, InputEvent::PressEnter { .. }) {
                shell.open_address(window, cx);
            }
        })
        .detach();
        let (changed, events) = async_channel::bounded(1);
        cx.spawn_in(window, async move |shell, cx| {
            while events.recv().await.is_ok() {
                if shell
                    .update_in(cx, |shell, window, cx| {
                        let key = shell.active_key();
                        if let Some(page) = shell.web.pages.get_mut(&key) {
                            if let Ok(url) = page.view.url() {
                                if !url.is_empty() && url != "about:blank" && url != page.location {
                                    let editing =
                                        shell.web.input.read(cx).value().as_ref() != page.location;
                                    page.location = url.clone();
                                    if !editing {
                                        shell
                                            .web
                                            .input
                                            .update(cx, |v, cx| v.set_value(url, window, cx));
                                    }
                                    cx.notify();
                                }
                            }
                        }
                    })
                    .is_err()
                {
                    break;
                }
            }
        })
        .detach();
        let (create, requests) = async_channel::unbounded();
        cx.spawn_in(window, async move |shell, cx| {
            // WebView2 runs a nested Windows message loop during construction.
            // Take a short GPUI update to read the window, then release it before the COM call.
            while let Ok(key) = requests.recv().await {
                let Ok(Some((url, parent, environment))) =
                    shell.update_in(cx, |shell, window, _| {
                        let url = shell.web.pending.get(&key)?.clone();
                        let parent = HasWindowHandle::window_handle(window).map(|h| h.as_raw());
                        let environment = shell
                            .web
                            .pages
                            .values()
                            .next()
                            .map(|p| p.view.environment());
                        Some((url, parent, environment))
                    })
                else {
                    continue;
                };
                let changed = changed.clone();
                let result = (|| -> Result<WebView, Box<dyn std::error::Error>> {
                    let RawWindowHandle::Win32(hwnd) = parent? else {
                        return Err("Expected a Win32 window".into());
                    };
                    // SAFETY: Wry reads this HWND on the same UI thread, directly after
                    // the live window lookup. It creates the native child before pumping messages.
                    let parent = unsafe { WindowHandle::borrow_raw(RawWindowHandle::Win32(hwnd)) };
                    let data = PathBuf::from(
                        std::env::var_os("LOCALAPPDATA").ok_or("LOCALAPPDATA is unavailable")?,
                    )
                    .join("Arcium GPUI")
                    .join("WebView2");
                    std::fs::create_dir_all(&data)?;
                    let mut context = WebContext::new(Some(data));

                    let mut builder = WebViewBuilder::new_with_web_context(&mut context)
                        .with_additional_browser_args("")
                        .with_browser_extensions_enabled(true)
                        .with_url(url.as_str())
                        .with_visible(false)
                        .with_focused(false)
                        .with_devtools(false)
                        .with_navigation_handler(|address| {
                            url::Url::parse(&address)
                                .is_ok_and(|u| matches!(u.scheme(), "https" | "http"))
                        })
                        .with_new_window_req_handler(|_, _| NewWindowResponse::Deny)
                        .with_download_started_handler(|_, _| false)
                        .with_on_page_load_handler(move |_, _| {
                            let _ = changed.try_send(());
                        });
                    if let Some(env) = environment {
                        builder = builder.with_environment(env);
                    }
                    Ok(builder.build_as_child(&parent)?)
                })();
                let finished = shell.update_in(cx, |s, _, cx| {
                    let Some(latest) = s.web.pending.remove(&key) else {
                        return;
                    };
                    let page = result.and_then(|view| {
                        if latest != url {
                            view.load_url(latest.as_str())?;
                        }
                        Ok(Page {
                            view,
                            last_bounds: Cell::new(None),
                            location: latest.into(),
                        })
                    });
                    match page {
                        Ok(page) => {
                            s.web.pages.insert(key, page);
                        }
                        Err(error) if s.active_key() == key => {
                            s.status = format!("Could not open page: {error}");
                        }
                        Err(_) => {}
                    }
                    cx.notify();
                });
                if finished.is_err() {
                    break;
                }
            }
        })
        .detach();
        Self {
            input,
            pages: HashMap::new(),
            pending: HashMap::new(),
            create,
            extensions: Default::default(),
        }
    }
}

impl Shell {
    pub(super) fn active_key(&self) -> Key {
        (self.selected, self.spaces[self.selected].active())
    }

    pub(super) fn finish_switch(&mut self, old: Key, window: &mut Window, cx: &mut Context<Self>) {
        let key = self.active_key();
        if old == key {
            return;
        }
        if let Some(page) = self.web.pages.get(&old) {
            if let Err(err) = page.view.set_visible(false) {
                self.status = format!("Could not hide the previous page: {err}");
                self.web.pages.remove(&old);
            } else {
                page.last_bounds.set(None);
            }
        }
        let url = self
            .web
            .pages
            .get_mut(&key)
            .map(|page| {
                if let Ok(url) = page.view.url() {
                    page.location = url;
                }
                page.location.clone()
            })
            .unwrap_or_default();
        self.web
            .input
            .update(cx, |v, cx| v.set_value(url, window, cx));
    }

    pub(super) fn release_cleared_pages(&mut self) {
        self.web
            .pending
            .retain(|&(s, id), _| self.spaces[s].tabs().iter().any(|tab| tab.id == id));
        self.web
            .pages
            .retain(|&(s, id), _| self.spaces[s].tabs().iter().any(|tab| tab.id == id));
    }

    fn open_address(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        let address = self.web.input.read(cx).value();
        let key = self.active_key();
        self.status = match web_address(&address) {
            Err(error) => error.to_owned(),
            Ok(url) => {
                self.web
                    .input
                    .update(cx, |v, cx| v.set_value(url.as_str().to_owned(), window, cx));
                if let Some(page) = self.web.pages.get_mut(&key) {
                    match page.view.load_url(url.as_str()) {
                        Ok(()) => {
                            page.location = url.into();
                            String::new()
                        }
                        Err(error) => format!("Could not open page: {error}"),
                    }
                } else {
                    if self.web.pending.insert(key, url).is_none() {
                        if self.web.create.try_send(key).is_err() {
                            self.web.pending.remove(&key);
                            self.status = "Page creation is unavailable.".into();
                            cx.notify();
                            return;
                        }
                    }
                    String::new()
                }
            }
        };
        cx.notify();
    }

    pub(super) fn web_pane(&self, cx: &mut Context<Self>) -> impl IntoElement + use<> {
        let key = self.active_key();
        let shell = cx.weak_entity();
        let bar = div()
            .flex()
            .items_center()
            .gap_2()
            .p_2()
            .child(div().flex_1().min_w_0().child(Input::new(&self.web.input)))
            .child(
                button("extensions", "Extensions", self.web.extensions.open)
                    .on_click(cx.listener(|s, _, w, cx| s.toggle_extensions(w, cx))),
            )
            .child(
                button("go", "Go", false)
                    .on_click(cx.listener(|s, _, w, cx| s.open_address(w, cx))),
            );
        let mut pane = div()
            .flex_col()
            .flex()
            .flex_1()
            .min_w_0()
            .h_full()
            .child(bar);
        if self.web.extensions.open {
            pane = pane.child(self.extension_panel(cx));
        }
        if !self.status.is_empty() {
            pane = pane.child(div().px_3().child(self.status.clone()));
        }
        if self.web.pages.contains_key(&key) {
            pane = pane.child(
                canvas(
                    move |bounds, window, cx| {
                        let Some(entity) = shell.upgrade() else {
                            return;
                        };
                        let Some(page) = entity.read(cx).web.pages.get(&key) else {
                            return;
                        };
                        let layout = (bounds, window.scale_factor());
                        if page.last_bounds.get() == Some(layout) {
                            return;
                        }
                        let rect = Rect {
                            position: LogicalPosition::new(
                                f32::from(bounds.origin.x),
                                f32::from(bounds.origin.y),
                            )
                            .into(),
                            size: LogicalSize::new(
                                f32::from(bounds.size.width),
                                f32::from(bounds.size.height),
                            )
                            .into(),
                        };
                        let needs_show = page.last_bounds.get().is_none();
                        let result = page.view.set_bounds(rect).and_then(|_| {
                            if needs_show {
                                page.view.set_visible(true)
                            } else {
                                Ok(())
                            }
                        });
                        page.last_bounds.set(Some(layout));
                        if let Err(error) = result {
                            window.defer(cx, move |_, cx| {
                                entity.update(cx, |s, cx| {
                                    s.web.pages.remove(&key);
                                    s.status = format!("Could not display page: {error}");
                                    cx.notify();
                                })
                            });
                        }
                    },
                    |_, _, _, _| {},
                )
                .flex_1()
                .w_full(),
            );
        }
        pane
    }
}
