use rune::{Context, Source, Sources, Vm};
use std::{env, error::Error, fs, path::Path, sync::Arc};

fn main() -> Result<(), Box<dyn Error>> {
    let context = Context::with_default_modules()?;
    let mut sources = Sources::new();
    sources.insert(Source::memory(include_str!("../tidy.rn"))?)?;
    let unit = rune::prepare(&mut sources).with_context(&context).build()?;
    let mut vm = Vm::new(Arc::new(context.runtime()?), Arc::new(unit));
    let value: i64 = rune::from_value(vm.call(["minimum_tabs_per_site"], ())?)?;
    if !(2..=i32::MAX as i64).contains(&value) {
        return Err("minimum_tabs_per_site must be between 2 and i32::MAX".into());
    }
    let generated = format!("pub const MINIMUM_TABS_PER_SITE: usize = {value};\n");
    let output = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../native/tidy/policy.rs");
    match env::args().skip(1).collect::<Vec<_>>().as_slice() {
        [flag] if flag == "--write" => fs::write(output, generated)?,
        [flag] if flag == "--check" => {
            if fs::read_to_string(output)?.replace("\r\n", "\n") != generated {
                return Err("run the policy generator with --write to update policy.rs".into());
            }
        }
        [] => print!("{generated}"),
        _ => return Err("expected --check or --write".into()),
    }
    Ok(())
}
