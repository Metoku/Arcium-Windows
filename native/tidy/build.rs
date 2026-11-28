fn main() {
    cxx_build::bridge("tidy.rs")
        .std("c++17")
        .compile("tidy-bridge");
    println!("cargo:rerun-if-changed=tidy.rs");
}
