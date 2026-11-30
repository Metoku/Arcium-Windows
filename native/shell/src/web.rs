use super::{Shell, button};
use arcium_shell::web_address;
use gpui::{
    AppContext, Bounds, Context, Entity, IntoElement, ParentElement, Pixels,
    StatefulInteractiveElement, Styled, Window, canvas, div,
};
use gpui_component::input::{Input, InputEvent, InputState};
use std::{cell::Cell, collections::HashMap, path::PathBuf};
use wry::{
    NewWindowResponse, Rect, WebContext, WebView, WebViewBuilder, WebViewBuilderExtWindows,
    WebViewExtWindows,
    dpi::{LogicalPosition, LogicalSize},
};

type Key = (usize, usize);

struct Page {
    view: WebView,
    last_bounds: Cell<Option<(Bounds<Pixels>, f32)>>,
    location: String,
}

pub(super) struct Pages {
    input: Entity<InputState>,
    pages: HashMap<Key, Page>,
    changed: async_channel::Sender<()>,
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
        Self {
            input,
            pages: HashMap::new(),
            changed,
        }
    }

    fn navigate(
        &mut self,
        key: Key,
        address: &str,
        window: &Window,
    ) -> Result<(), Box<dyn std::error::Error>> {
        let url = web_address(address)?;
        if let Some(page) = self.pages.get(&key) {
            page.view.load_url(url.as_str())?;
            return Ok(());
        }
        let data =
            PathBuf::from(std::env::var_os("LOCALAPPDATA").ok_or("LOCALAPPDATA is unavailable")?)
                .join("Arcium GPUI")
                .join("WebView2");
        std::fs::create_dir_all(&data)?;
        let mut context = WebContext::new(Some(data));
        let changed = self.changed.clone();
        let mut builder = WebViewBuilder::new_with_web_context(&mut context)
            .with_additional_browser_args("")
            .with_url(url.as_str())
            .with_visible(false)
            .with_focused(false)
            .with_devtools(false)
            .with_navigation_handler(|address| {
                url::Url::parse(&address).is_ok_and(|u| matches!(u.scheme(), "https" | "http"))
            })
            .with_new_window_req_handler(|_, _| NewWindowResponse::Deny)
            .with_download_started_handler(|_, _| false)
            .with_on_page_load_handler(move |_, _| {
                let _ = changed.try_send(());
            });
        if let Some(existing) = self.pages.values().next() {
            builder = builder.with_environment(existing.view.environment());
        }
        let view = builder.build_as_child(window)?;
        self.pages.insert(
            key,
            Page {
                view,
                last_bounds: Cell::new(None),
                location: url.into(),
            },
        );
        Ok(())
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
            .pages
            .retain(|&(s, id), _| self.spaces[s].tabs().iter().any(|tab| tab.id == id));
    }

    fn open_address(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        let address = self.web.input.read(cx).value();
        let key = self.active_key();
        self.status = match self.web.navigate(key, &address, window) {
            Ok(()) => {
                if let Ok(url) = web_address(&address) {
                    self.web
                        .input
                        .update(cx, |v, cx| v.set_value(url.as_str().to_owned(), window, cx));
                    if let Some(page) = self.web.pages.get_mut(&key) {
                        page.location = url.into();
                    }
                }
                String::new()
            }
            Err(err) => format!("Could not open page: {err}"),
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
