use super::{Key, Pages, Shell, button};
use gpui::{Context, IntoElement, Window, prelude::*, px};
use webview2_com::{
    DocumentTitleChangedEventHandler, HistoryChangedEventHandler, SourceChangedEventHandler,
    take_pwstr,
};
use windows_core::{BOOL, PWSTR};
use wry::{WebView, WebViewExtWindows};

#[derive(Default, PartialEq)]
pub(super) struct State {
    title: String,
    back: bool,
    forward: bool,
}

pub(super) enum Action {
    Back,
    Forward,
    Reload,
}

impl State {
    fn read(view: &WebView) -> windows_core::Result<Self> {
        let native = view.webview();
        let (mut back, mut forward) = (BOOL::default(), BOOL::default());
        let mut title = PWSTR::null();
        // Wry and these WebView2 getters run on the owning UI thread.
        unsafe {
            native.CanGoBack(&mut back)?;
            native.CanGoForward(&mut forward)?;
            native.DocumentTitle(&mut title)?;
            Ok(Self {
                title: take_pwstr(title),
                back: back.as_bool(),
                forward: forward.as_bool(),
            })
        }
    }
}

pub(super) fn watch(
    view: &WebView,
    key: Key,
    changed: &async_channel::Sender<Key>,
) -> windows_core::Result<()> {
    let native = view.webview();
    // Callbacks only enqueue a key; never reenter GPUI while handling COM events.
    // WebView2 releases these handlers when the owning child webview closes.
    let history = changed.clone();
    let source = changed.clone();
    let title = changed.clone();
    let mut token = 0;
    unsafe {
        native.add_HistoryChanged(
            &HistoryChangedEventHandler::create(Box::new(move |_, _| {
                let _ = history.try_send(key);
                Ok(())
            })),
            &mut token,
        )?;
        native.add_SourceChanged(
            &SourceChangedEventHandler::create(Box::new(move |_, _| {
                let _ = source.try_send(key);
                Ok(())
            })),
            &mut token,
        )?;
        native.add_DocumentTitleChanged(
            &DocumentTitleChangedEventHandler::create(Box::new(move |_, _| {
                let _ = title.try_send(key);
                Ok(())
            })),
            &mut token,
        )?;
    }
    Ok(())
}

impl Pages {
    pub(crate) fn title(&self, key: Key) -> Option<&str> {
        self.pages
            .get(&key)
            .map(|p| p.navigation.title.as_str())
            .filter(|s| !s.is_empty())
    }
}

impl Shell {
    pub(super) fn refresh_navigation(
        &mut self,
        key: Key,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        let active = self.active_key() == key;
        let Some(page) = self.web.pages.get_mut(&key) else {
            return;
        };
        if let Ok(state) = State::read(&page.view) {
            if page.navigation != state {
                page.navigation = state;
                cx.notify();
            }
        }
        if let Ok(url) = page.view.url() {
            if !url.is_empty() && url != "about:blank" && url != page.location {
                let editing = self.web.input.read(cx).value().as_ref() != page.location;
                page.location = url.clone();
                if active && !editing {
                    self.web
                        .input
                        .update(cx, |v, cx| v.set_value(url, window, cx));
                }
                cx.notify();
            }
        }
    }

    fn can_navigate(&self, action: &Action) -> bool {
        self.web
            .pages
            .get(&self.active_key())
            .is_some_and(|page| match action {
                Action::Back => page.navigation.back,
                Action::Forward => page.navigation.forward,
                Action::Reload => true,
            })
    }

    pub(super) fn navigation_button(
        &self,
        id: &'static str,
        label: &'static str,
        width: f32,
        action: Action,
        cx: &mut Context<Self>,
    ) -> impl IntoElement + use<> {
        let enabled = self.can_navigate(&action);
        button(id, label, false)
            .w(px(width))
            .px_0()
            .text_center()
            .when(!enabled, |b| b.opacity(0.4).cursor_default())
            .on_click(cx.listener(move |s, _, w, cx| {
                if !s.can_navigate(&action) {
                    return;
                }
                let page = &s.web.pages[&s.active_key()];
                // An explicit history/reload action discards an unsubmitted address edit.
                s.web
                    .input
                    .update(cx, |v, cx| v.set_value(page.location.clone(), w, cx));
                let native = page.view.webview();
                let result = unsafe {
                    match action {
                        Action::Back => native.GoBack(),
                        Action::Forward => native.GoForward(),
                        Action::Reload => native.Reload(),
                    }
                };
                s.status = result
                    .err()
                    .map(|e| format!("Navigation failed: {e}"))
                    .unwrap_or_default();
                cx.notify();
            }))
    }
}
