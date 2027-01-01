# Third-party code in packport-native

packport-native is MIT-licensed (see LICENSE). Its wheels also contain the code below, compiled in
statically. Anyone shipping the wheel (or a program built around it) ships these licenses with it.
Copies of the license texts, with their copyright lines, are in `licenses/`, and the wheel carries
them (with this file) in its `.dist-info/licenses` folder.

## Rust crates linked into the module

| Crate | Version | License | License files (in the crate package) | Upstream |
|---|---|---|---|---|
| cfg-if | 1.0.5 | MIT OR Apache-2.0 | taken under MIT: `LICENSE-MIT` (copied to `licenses/cfg-if-LICENSE-MIT`) | https://github.com/rust-lang/cfg-if |
| crc32fast | 1.5.2 | MIT OR Apache-2.0 | taken under MIT: `LICENSE-MIT` (copied to `licenses/crc32fast-LICENSE-MIT`) | https://github.com/srijs/rust-crc32fast |
| libc | 0.2.191 | MIT OR Apache-2.0 | taken under MIT: `LICENSE-MIT` (copied to `licenses/libc-LICENSE-MIT`) | https://github.com/rust-lang/libc |
| memchr | 2.8.3 | Unlicense OR MIT | taken under MIT: `LICENSE-MIT` (copied to `licenses/memchr-LICENSE-MIT`) | https://github.com/BurntSushi/memchr |
| once_cell | 1.21.4 | MIT OR Apache-2.0 | taken under MIT: `LICENSE-MIT` (copied to `licenses/once_cell-LICENSE-MIT`) | https://github.com/matklad/once_cell |
| pyo3 | 0.29.0 | MIT OR Apache-2.0 | taken under MIT: `LICENSE-MIT` (copied to `licenses/pyo3-LICENSE-MIT`) | https://github.com/pyo3/pyo3 |
| pyo3-ffi | 0.29.0 | MIT OR Apache-2.0 | taken under MIT: `LICENSE-MIT` (copied to `licenses/pyo3-LICENSE-MIT`) | https://github.com/pyo3/pyo3 |
| Rust standard library | the toolchain's | MIT OR Apache-2.0 | taken under MIT: `LICENSE-MIT` in https://github.com/rust-lang/rust | https://github.com/rust-lang/rust |

Where a crate offers a choice, packport-native takes the MIT terms.
The crate packages are at `https://crates.io/api/v1/crates/<name>/<version>/download` (and in
the local cargo registry after a build). `cargo tree -e normal` in `native/` lists them.

Used only while building, so not in the wheel: heck 0.5.0, proc-macro2 1.0.107, pyo3-macros 0.29.0, pyo3-macros-backend 0.29.0, quote 1.0.47, syn 2.0.119, unicode-ident 1.0.27.
