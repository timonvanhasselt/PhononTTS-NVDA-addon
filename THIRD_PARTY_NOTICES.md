# Third-party notices and component licences

This file identifies the principal components used by PhononTTS for NVDA. It is not a substitute for the complete licence texts or the licence terms on the linked upstream pages. The release workflow also generates a dependency-level Rust licence report from the actual `ptts-ffi` Cargo dependency graph.

## Project components

| Component | Location / form | Licence | Notes |
|---|---|---|---|
| NVDA speech-driver integration | `synthDrivers/phonon.py` | GNU GPL-2.0-or-later | The driver imports and uses NVDA APIs. This follows the licensing approach of the current NVDA add-on template and NVDA add-on development guidance. |
| Process-isolated host | `patches/ptts_host.rs`, built as `ptts_host.exe` | MIT | Independent helper process; source is provided in this repository. |
| Phonon FFI runtime | Sonic patch plus the resulting `ptts_ffi.dll` | Apache-2.0 for this combined build | The upstream `gradium-ai/xn-ptts` code is offered under MIT OR Apache-2.0. This build selects Apache-2.0 so it can be combined with `libsonic`, which is Apache-2.0. The upstream copyright and licence notices must be retained. |

## Direct upstream components

### Gradium `xn-ptts`

- Source: <https://github.com/gradium-ai/xn-ptts>
- Pinned source commit used by the build: `87c62412e8c331d6a36c30a25387ded56353877b`
- Upstream code licence: MIT OR Apache-2.0, at the recipient's option.
- This project changes `ptts-ffi` by adding the `libsonic` processing path and the `ptts_speak_pcm16` C interface. The patch is applied during CI to the pinned source revision.
- Preserve the upstream `LICENSE-MIT` and `LICENSE-APACHE` files when redistributing source or binary releases. The CI build retains the source checkout for auditability.

### `libsonic` 0.1.1

- Crate: <https://crates.io/crates/libsonic/0.1.1>
- Repository: <https://github.com/ZirekHQ/libsonic-rs>
- Licence: Apache-2.0.
- The crate describes itself as a safe Rust port of Sonic and states that it has no runtime dependencies. Retain its Apache-2.0 licence and NOTICE attributions when distributing the resulting DLL.

## Model files — separate download, not included

The model repository is <https://huggingface.co/gradium/phonon-40m-nl>.

Gradium identifies the weights, tokenizer and voices in this repository as **CC BY-NC 4.0**. This is a non-commercial licence and is not an OSI-approved open-source software licence. The model files are gated, are not stored in this source repository, are not fetched by CI, and are excluded from the `.nvda-addon` package. Users must access Hugging Face, accept the model terms themselves and download the needed files themselves.

The model licence applies to the downloaded model assets, including the GGUF weights, tokenizer and default voice. Converting the model to another file format does not remove its licence restrictions. Gradium requests attribution, a link to the licence and an indication of changes when redistributing those assets. This project does not redistribute them.

The model licence does **not** change the licence of the independently distributed NVDA driver or Rust runtime code. Conversely, the code licences do not grant rights to use the model commercially.

## Rust dependencies identified by the Windows x64 dependency graph

The current Windows x64 `ptts-ffi` dependency graph reports these additional third-party licence families and packages:

- `colored` 3.1.1 — MPL-2.0 ([crate source](https://crates.io/crates/colored/3.1.1)).
- `option-ext` 0.2.0 — MPL-2.0 ([crate source](https://crates.io/crates/option-ext/0.2.0)).
- `symphonia` 0.5.5 and the Symphonia component crates shown in the generated report — MPL-2.0 ([crate source](https://crates.io/crates/symphonia/0.5.5)). The exact component packages and versions are listed in `Cargo.lock` and `Rust-dependency-licenses.html`.
- `git-version` 0.3.9 and `git-version-macro` 0.3.9 — BSD-2-Clause ([git-version source](https://crates.io/crates/git-version/0.3.9), [git-version-macro source](https://crates.io/crates/git-version-macro/0.3.9)).

The MPL-2.0 and BSD-2-Clause identifiers are accepted by `cargo-about` so the report can be generated; accepting them does not change or replace those crates' licences and does not relicense this project. Preserve the copyright and licence notices. MPL-2.0 has source-availability and notice conditions for covered software distributed in executable form; the corresponding crate source is available from the linked crates.io package pages at the versions pinned by `Cargo.lock`. BSD-2-Clause requires the copyright notice, conditions, and disclaimer to be retained in source distributions and reproduced in documentation or other materials accompanying binary distributions.

Review the generated dependency report and exact crate sources/versions whenever `Cargo.lock` changes. This notice is an inventory aid, not legal advice.

## Transitive Rust dependencies

`Cargo.lock` pins the concrete crate versions used to build `ptts-ffi`. The release workflow runs `cargo-about` against the `ptts-ffi` dependency graph and includes the resulting `Rust-dependency-licenses.html` in the add-on's `doc/` folder. That generated report is the version-specific inventory of transitive Rust crate licences for that build. Review it for every release; do not assume that future dependency updates keep the same licence inventory.

## NVDA and Windows

- NVDA is a separate project published by NV Access under a modified GNU GPL v2 or later with specific exceptions. This add-on is intended to run inside NVDA and follows the NVDA add-on licensing guidance.
- The Windows operating system libraries used by the host are platform components and are not vendored in this repository.
- The host and FFI DLL are built with static CRT linkage. This avoids requiring users to install a separate Microsoft Visual C++ Redistributable for these binaries; it does not remove Windows system-library dependencies.

## Important distinction

The code in this repository is open source under the component licences stated above. The Dutch Phonon 40M model is **not** permissively licensed: it is CC BY-NC 4.0. Therefore the complete experience cannot be advertised as commercially reusable without restriction. Commercial use of the model is not permitted by that model licence.
