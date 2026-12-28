#[pyo3::pymodule]
mod graphrelay_core {
    /// Return the version of the compiled Rust library.
    #[pyo3::pyfunction]
    fn version() -> &'static str {
        env!("CARGO_PKG_VERSION")
    }
}
