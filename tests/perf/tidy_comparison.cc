// Compare the previous sidebar algorithm with the actual C++/Rust bridge.
// Feed both planners identical already-resolved site keys.
#include "arcium-tidy/tidy.rs.h"

#include <algorithm>
#include <chrono>
#include <cstddef>
#include <iostream>
#include <map>
#include <random>
#include <string>
#include <vector>

using Sites = std::vector<std::string>;
using Groups = std::vector<std::vector<int>>;

static Groups Original(const Sites& sites) {
  std::map<std::string, std::vector<int>> by_site;
  for (size_t i = 0; i < sites.size(); ++i) {
    if (!sites[i].empty())
      by_site[sites[i]].push_back(static_cast<int>(i));
  }
  Groups groups;
  for (auto& [key, indices] : by_site) {
    if (indices.size() >= 2)
      groups.push_back(std::move(indices));
  }
  return groups;
}

static auto RustPlan(const Sites& sites) {
  std::string keys;
  std::vector<size_t> ends;
  ends.reserve(sites.size());
  for (const auto& site : sites) {
    keys.append(site);
    ends.push_back(keys.size());
  }
  return arcium::tidy::plan_groups(
      {reinterpret_cast<const uint8_t*>(keys.data()), keys.size()},
      {ends.data(), ends.size()});
}

static bool Equivalent(const Sites& sites) {
  auto groups = Original(sites);
  const auto plan = RustPlan(sites);
  if (groups.size() != plan.ends.size()) return false;
  size_t pos = 0;
  for (size_t i = 0; i < groups.size(); ++i) {
    for (int index : groups[i]) {
      if (pos >= plan.indices.size() || size_t(index) != plan.indices[pos++])
        return false;
    }
    if (pos != plan.ends[i]) return false;
  }
  return pos == plan.indices.size();
}

template <class Planner>
static double Time(Planner planner, const Sites& sites, int repeats) {
  size_t sum = 0;
  const auto start = std::chrono::steady_clock::now();
  for (int i = 0; i < repeats; ++i) sum += planner(sites);
  const auto elapsed = std::chrono::steady_clock::now() - start;
  static volatile size_t sink;
  sink = sum;
  return std::chrono::duration<double, std::micro>(elapsed).count() / repeats;
}

int main() {
  std::mt19937 rng(53);
  for (int count : {0, 1, 2, 10, 100, 1000}) {
    for (int site_count : {1, 8, 97, 1000}) {
      Sites sites;
      for (int i = 0; i < count; ++i) {
        sites.push_back(rng() % 7 == 0 ? "" :
            "example-" + std::to_string(rng() % site_count) + ".test");
      }
      if (!Equivalent(sites)) return 1;
      const int repeats = 100000 / std::max(10, count);
      const auto old_us = Time([](const Sites& s) { return Original(s).size(); }, sites, repeats);
      const auto new_us = Time([](const Sites& s) { return RustPlan(s).ends.size(); }, sites, repeats);
      std::cout << count << ',' << site_count << ',' << old_us << ',' << new_us << '\n';
    }
  }
}
