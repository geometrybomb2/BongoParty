use std::path::Path;
fn main() {
    let path = std::env::args().nth(1).expect("model directory");
    if let Err(error) = bongocat_overlay::run_party_native_probe(Path::new(&path), 30) {
        eprintln!("{error}");
        std::process::exit(1);
    }
}
