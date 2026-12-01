#[cfg(windows)]
mod web;
use arcium_shell::{SidebarPolicy, Space};
use gpui::{
    App, Application, Bounds, Context, Div, ElementId, SharedString, Stateful, TitlebarOptions,
    Window, WindowBounds, WindowOptions, div, prelude::*, px, rgb, size,
};

struct Shell {
    spaces: [Space; 2],
    selected: usize,
    #[cfg(windows)]
    web: web::Pages,
    policy: SidebarPolicy,
    status: String,
}

fn button(
    id: impl Into<ElementId>,
    label: impl Into<SharedString>,
    selected: bool,
) -> Stateful<Div> {
    div()
        .id(id)
        .h(px(32.))
        .flex_shrink_0()
        .child(label.into())
        .px_3()
        .py_1()
        .rounded_md()
        .cursor_pointer()
        .bg(rgb(if selected { 0x354668 } else { 0x242a38 }))
        .hover(|style| style.bg(rgb(0x354668)))
}

impl Render for Shell {
    fn render(&mut self, _: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        let space = &self.spaces[self.selected];
        let mut sidebar = div()
            .w(px(244.))
            .h_full()
            .flex()
            .flex_col()
            .gap_2()
            .p_3()
            .bg(rgb(0x191d29))
            .child(div().h(px(24.)).child("Spaces"));
        for (i, item) in self.spaces.iter().enumerate() {
            sidebar = sidebar.child(
                button(("space", i), item.name, i == self.selected).on_click(cx.listener(
                    move |this, _, _window, cx| {
                        #[cfg(windows)]
                        let old = this.active_key();
                        this.selected = i;
                        this.status.clear();
                        #[cfg(windows)]
                        this.finish_switch(old, _window, cx);
                        cx.notify();
                    },
                )),
            );
        }
        let mut rows = div()
            .id("tabs")
            .min_h_0()
            .flex_1()
            .overflow_y_scroll()
            .flex()
            .flex_col()
            .gap_1();
        for tab in space.tabs() {
            let id = tab.id;
            let title = format!("Tab {id}");
            #[cfg(windows)]
            let title = self
                .web
                .title((self.selected, id))
                .unwrap_or(&title)
                .to_owned();
            let title = if tab.pinned {
                format!("Pinned · {title}")
            } else {
                title
            };
            let select = button(("tab", id), title, id == space.active())
                .flex_1()
                .min_w_0()
                .truncate()
                .on_click(cx.listener(move |this, _, _window, cx| {
                    #[cfg(windows)]
                    let old = this.active_key();
                    this.spaces[this.selected].select(id);
                    this.status.clear();
                    #[cfg(windows)]
                    this.finish_switch(old, _window, cx);
                    cx.notify();
                }));
            rows = rows.child(
                div().flex().flex_shrink_0().gap_1().child(select).child(
                    button(("close-tab", id), "×", false)
                        .w(px(32.))
                        .px_0()
                        .text_center()
                        .on_click(cx.listener(move |this, _, _window, cx| {
                            #[cfg(windows)]
                            let old = this.active_key();
                            this.spaces[this.selected].close(id);
                            this.status.clear();
                            #[cfg(windows)]
                            {
                                this.finish_switch(old, _window, cx);
                                this.release_cleared_pages();
                            }
                            cx.notify();
                        })),
                ),
            );
        }
        let pinned = space
            .tabs()
            .iter()
            .any(|t| t.id == space.active() && t.pinned);
        sidebar = sidebar
            .child(div().h(px(24.)).child("Tabs"))
            .child(rows)
            .child(
                button("new", "New Tab", false).on_click(cx.listener(|this, _, _window, cx| {
                    #[cfg(windows)]
                    let old = this.active_key();
                    this.spaces[this.selected].new_tab();
                    this.status.clear();
                    #[cfg(windows)]
                    this.finish_switch(old, _window, cx);
                    cx.notify();
                })),
            )
            .child(
                button("pin", if pinned { "Unpin tab" } else { "Pin tab" }, false).on_click(
                    cx.listener(|this, _, _, cx| {
                        this.spaces[this.selected].toggle_pin();
                        this.status.clear();
                        cx.notify();
                    }),
                ),
            )
            .child(
                button("clear", "Clear background tabs", false).on_click(cx.listener(
                    |this, _, _, cx| {
                        this.status = match this.spaces[this.selected].clear(&mut this.policy) {
                            Ok(0) => "No background tabs to clear.".into(),
                            Ok(1) => "Closed 1 background tab.".into(),
                            Ok(n) => format!("Closed {n} background tabs."),
                            Err(err) => format!("Clear failed: {err}"),
                        };
                        #[cfg(windows)]
                        this.release_cleared_pages();
                        cx.notify();
                    },
                )),
            );
        let layout = div()
            .size_full()
            .flex()
            .bg(rgb(0x10131a))
            .text_color(rgb(0xe0e6ef))
            .child(sidebar);
        #[cfg(windows)]
        let layout = layout.child(self.web_pane(cx));
        #[cfg(not(windows))]
        let layout = layout.child(
            div()
                .flex_1()
                .p_6()
                .flex()
                .flex_col()
                .gap_2()
                .child(
                    div()
                        .text_xl()
                        .child(format!("{} · Tab {}", space.name, space.active())),
                )
                .child(self.status.clone()),
        );
        layout
    }
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    // GPUI's DirectComposition target is above child HWNDs. Use its HWND
    // swap chain so the WebView2 child paints above the shell background.
    #[cfg(windows)]
    unsafe {
        std::env::set_var("GPUI_DISABLE_DIRECT_COMPOSITION", "1")
    };
    let policy = SidebarPolicy::load()?;
    Application::new().run(move |cx: &mut App| {
        #[cfg(windows)]
        gpui_component::init(cx);
        cx.on_window_closed(|cx| {
            if cx.windows().is_empty() {
                cx.quit();
            }
        })
        .detach();
        let bounds = Bounds::centered(None, size(px(960.), px(600.)), cx);
        cx.open_window(
            WindowOptions {
                window_bounds: Some(WindowBounds::Windowed(bounds)),
                titlebar: Some(TitlebarOptions {
                    title: Some("Arcium · GPUI prototype".into()),
                    ..Default::default()
                }),
                ..Default::default()
            },
            |_window, cx| {
                let shell = cx.new(|_cx| Shell {
                    #[cfg(windows)]
                    web: web::Pages::new(_window, _cx),
                    spaces: [Space::new("Personal"), Space::new("Work")],
                    selected: 0,
                    policy,
                    status: String::new(),
                });
                #[cfg(windows)]
                let shell = cx.new(|cx| gpui_component::Root::new(shell, _window, cx));
                shell
            },
        )
        .expect("could not open the Arcium prototype window");
        cx.activate(true);
    });
    Ok(())
}
