fn main() {
    if let Err(error) = bongocat_overlay::run_party_native_worker() {
        eprintln!("{error}");
        std::process::exit(1);
    }
}
