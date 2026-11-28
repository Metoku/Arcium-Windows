mod policy;

#[cxx::bridge(namespace = "arcium::tidy")]
mod ffi {
    struct Plan {
        indices: Vec<usize>,
        ends: Vec<usize>,
    }

    extern "Rust" {
        fn plan_groups(keys: &[u8], ends: &[usize]) -> Plan;
        fn minimum_group_size() -> usize;
    }
}

fn minimum_group_size() -> usize {
    policy::MINIMUM_TABS_PER_SITE
}

fn plan_groups(keys: &[u8], ends: &[usize]) -> ffi::Plan {
    let mut plan = ffi::Plan { indices: Vec::new(), ends: Vec::new() };
    let mut sorted = Vec::with_capacity(ends.len());
    let mut start = 0;
    for (index, &end) in ends.iter().enumerate() {
        let Some(site) = keys.get(start..end) else { return plan };
        if !site.is_empty() {
            sorted.push((site, index));
        }
        start = end;
    }
    if start != keys.len() {
        return plan;
    }
    // Stable sorting keeps tabs from each site in their original order.
    sorted.sort_by_key(|entry| entry.0);
    for group in sorted.chunk_by(|a, b| a.0 == b.0) {
        if group.len() >= minimum_group_size() {
            plan.indices.extend(group.iter().map(|entry| entry.1));
            plan.ends.push(plan.indices.len());
        }
    }
    plan
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn malformed_or_incomplete_offsets_cannot_select_tabs() {
        for ends in [&[2, 1][..], &[1, 4], &[1, 2], &[]] {
            let plan = plan_groups(b"aaa", ends);
            assert!(plan.indices.is_empty() && plan.ends.is_empty());
        }
    }

    #[test]
    fn skipped_tabs_keep_their_original_indices() {
        let plan = plan_groups(b"babac", &[1, 1, 2, 3, 4, 5]);
        assert_eq!(plan.indices, [2, 4, 0, 3]);
        assert_eq!(plan.ends, [2, 4]);
    }
}
