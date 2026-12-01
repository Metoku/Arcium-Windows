use rune::{Context, Source, Sources, Vm};
use std::{error::Error, sync::Arc};

pub struct SidebarPolicy(Vm);

impl SidebarPolicy {
    pub fn load() -> Result<Self, Box<dyn Error>> {
        let context = Context::with_default_modules()?;
        let mut sources = Sources::new();
        sources.insert(Source::memory(include_str!("../sidebar.rn"))?)?;
        let unit = rune::prepare(&mut sources).with_context(&context).build()?;
        Ok(Self(Vm::new(Arc::new(context.runtime()?), Arc::new(unit))))
    }

    fn should_clear(&mut self, active: bool, pinned: bool) -> Result<bool, Box<dyn Error>> {
        Ok(rune::from_value(
            self.0.call(["should_clear"], (active, pinned))?,
        )?)
    }
}

pub struct Tab {
    pub id: usize,
    pub pinned: bool,
}

pub struct Space {
    pub name: &'static str,
    tabs: Vec<Tab>,
    active: usize,
    next_id: usize,
}

impl Space {
    pub fn new(name: &'static str) -> Self {
        Self {
            name,
            tabs: vec![Tab {
                id: 1,
                pinned: false,
            }],
            active: 1,
            next_id: 2,
        }
    }

    pub fn tabs(&self) -> &[Tab] {
        &self.tabs
    }
    pub fn active(&self) -> usize {
        self.active
    }

    pub fn new_tab(&mut self) {
        self.active = self.next_id;
        self.next_id += 1;
        self.tabs.push(Tab {
            id: self.active,
            pinned: false,
        });
    }

    pub fn select(&mut self, id: usize) {
        if self.tabs.iter().any(|tab| tab.id == id) {
            self.active = id;
        }
    }

    pub fn close(&mut self, id: usize) {
        let Some(index) = self.tabs.iter().position(|tab| tab.id == id) else {
            return;
        };
        self.tabs.remove(index);
        if self.tabs.is_empty() {
            self.new_tab();
        } else if self.active == id {
            self.active = self.tabs[index.min(self.tabs.len() - 1)].id;
        }
    }

    pub fn toggle_pin(&mut self) {
        if let Some(tab) = self.tabs.iter_mut().find(|tab| tab.id == self.active) {
            tab.pinned = !tab.pinned;
        }
    }

    pub fn clear(&mut self, policy: &mut SidebarPolicy) -> Result<usize, Box<dyn Error>> {
        let mut remove = Vec::new();
        for tab in &self.tabs {
            let active = tab.id == self.active;
            if policy.should_clear(active, tab.pinned)? && !active && !tab.pinned {
                remove.push(tab.id);
            }
        }
        // IDs increase in insertion order. Commit only after every script call succeeds.
        self.tabs
            .retain(|tab| remove.binary_search(&tab.id).is_err());
        Ok(remove.len())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn close_selects_a_neighbor_and_keeps_background_selection() {
        let mut space = Space::new("Personal");
        space.new_tab();
        space.new_tab();
        space.select(2);
        space.close(1);
        assert_eq!(space.active(), 2);
        space.close(2);
        assert_eq!(space.active(), 3);
        space.new_tab();
        space.close(4);
        assert_eq!(space.active(), 3);
        space.close(100);
        assert_eq!(space.tabs().len(), 1);
    }

    #[test]
    fn closing_the_last_pinned_tab_creates_a_fresh_unpinned_tab() {
        let mut spaces = [Space::new("Personal"), Space::new("Work")];
        spaces[0].toggle_pin();
        spaces[0].close(1);
        assert_eq!(spaces[0].tabs().len(), 1);
        assert_eq!(spaces[0].active(), 2);
        assert!(!spaces[0].tabs()[0].pinned);
        spaces[0].new_tab();
        assert_eq!(spaces[0].active(), 3);
        assert_eq!(spaces[1].active(), 1);
        assert_eq!(spaces[1].tabs().len(), 1);
    }

    #[test]
    fn rune_rule_protects_active_and_pinned_tabs() {
        let mut policy = SidebarPolicy::load().unwrap();
        for active in [false, true] {
            for pinned in [false, true] {
                assert_eq!(
                    policy.should_clear(active, pinned).unwrap(),
                    !active && !pinned
                );
            }
        }
    }

    #[test]
    fn clear_keeps_selection_pins_and_the_other_space() {
        let mut spaces = [Space::new("Personal"), Space::new("Work")];
        spaces[1].new_tab();
        let mut policy = SidebarPolicy::load().unwrap();
        let space = &mut spaces[0];
        space.toggle_pin();
        space.new_tab();
        space.new_tab();
        space.select(2);
        assert_eq!(space.clear(&mut policy).unwrap(), 1);
        assert_eq!(space.clear(&mut policy).unwrap(), 0);
        assert_eq!(space.active(), 2);
        assert_eq!(
            space.tabs().iter().map(|t| t.id).collect::<Vec<_>>(),
            [1, 2]
        );
        assert_eq!(spaces[1].tabs().len(), 2);
        assert_eq!(spaces[1].active(), 2);
    }
}

/// Accept explicit web addresses or a host with an implicit HTTPS scheme.
pub fn web_address(input: &str) -> Result<url::Url, &'static str> {
    let input = input.trim();
    if input.is_empty()
        || input
            .chars()
            .any(|c| c.is_whitespace() || c.is_control() || c == '\\')
    {
        return Err("Enter a web address.");
    }
    let url = if input.contains("://") {
        url::Url::parse(input)
    } else {
        url::Url::parse(&format!("https://{input}"))
    }
    .map_err(|_| "Enter a valid HTTP or HTTPS address.")?;
    if !matches!(url.scheme(), "http" | "https")
        || !url.has_host()
        || !url.username().is_empty()
        || url.password().is_some()
    {
        return Err("Use an HTTP or HTTPS address without embedded credentials.");
    }
    Ok(url)
}

#[cfg(test)]
mod address_tests {
    use super::*;
    #[test]
    fn accepts_web_addresses_and_ports() {
        assert_eq!(
            web_address(" example.org ").unwrap().as_str(),
            "https://example.org/"
        );
        assert_eq!(
            web_address("http://localhost:8090/a?b=c").unwrap().port(),
            Some(8090)
        );
    }
    #[test]
    fn rejects_non_web_input() {
        for input in [
            "",
            "two words",
            "file:///secret",
            "javascript:alert(1)",
            "data:text/html,x",
            "https://user:pass@example.org",
            "C:\\Windows",
        ] {
            assert!(web_address(input).is_err(), "{input}");
        }
    }
}
