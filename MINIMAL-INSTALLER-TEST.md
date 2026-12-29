# Minimal installer validation

**Date:** December 29, 2026

## Artifact and build

The final minimal command-line installer ISO is:

```text
/home/kettroni/nixos/result-minimal/iso/nixos-config-cli-25.11.20251117.89c2b23-x86_64-linux.iso
```

- Immutable store path: `/nix/store/2ckk47fpcl20cfxn05hh1vm5iy44vs21-nixos-config-cli-25.11.20251117.89c2b23-x86_64-linux.iso`
- Size: **1,316,339,712 bytes** (about **1.32 GB / 1.23 GiB**)
- SHA-256: `526871ba333b4b9a9ceae8810c8bcdff2b2e55d328cb4fcf8770d3d52632dd4f`

It was built with the checked-in lock file using:

```sh
nix build --no-update-lock-file --no-write-lock-file 'path:/home/kettroni/nixos#minimal-iso' --out-link result-minimal --max-jobs 1 --cores 2
```

The earlier graphical ISO was 2,919,235,584 bytes; this image is about 55% smaller by file size. That comparison does not establish USB capacity or reliability. Use this ISO's exact size and hash for any later USB verification; the old artifact's size and hash do not apply. No USB was flashed or physically tested here.

## What was validated

- The settings check, host-installer check, and NixOS MCP check builds passed with lock updates disabled. No pinned input revision was updated.
- An ordinary boot of this ISO in UEFI QEMU with 4 GiB RAM and 2 CPUs, with no kernel override, network, or target disk, reached the command-line live session and automatically logged in as `kettroni`. A screenshot was taken after 60 seconds and visually confirmed by the parent.
- In a separate diagnostic-serial QEMU run using the same ISO kernel/initrd and a fresh 48 GiB qcow disk, `install-host --dry-run` completed for existing host `personal-desktop` and new desktop-role host `minimal-test`. The disk was blank both before and after; the dry runs did not write it.
- The diagnostic run confirmed local `kettroni` UID 1000 with passwordless sudo, locked root and `nixos` accounts, a root-owned read-only media marker referent, embedded source and guide, active NetworkManager (`nmtui`), SSH disabled, and no graphical server. Nix command/flakes features were enabled.
- The live writable store tmpfs reported 3,663,114,240 bytes out of 4,070,125,568 bytes, approximately **90.00003%**, consistent with the configured `size=90%` upper bound. zram was enabled. No failed units were reported before shutdown.
- Both QEMU processes exited with status 0. The diagnostic shutdown reported `Failed unmounting /iso`; this live-media cleanup warning remains unresolved. It did not prevent the dry-run checks.

## Scope and limitations

The minimal ISO has a command-line-only live system and does not import the workstation profile or Home Manager. It embeds the same host-installer and shared configuration source; choosing `personal-desktop` or a new desktop-role host still targets the normal full installed desktop configuration.

An initial configuration attempt specified `size=90%` on a nested filesystem option, but the upstream installation-CD module's outer filesystem-map override discarded it. The final configuration force-overrides the whole ISO filesystem map while preserving the other ISO mounts, and the settings check now asserts the size option and `neededForBoot`. The tested and reported final artifact has SHA-256 `526871ba333b4b9a9ceae8810c8bcdff2b2e55d328cb4fcf8770d3d52632dd4f`; it is not the earlier build with SHA-256 `744ed2fb075467952c59bf2f58a0f5df091f8364faa8642ce0756f9e69df8a68`.

No full target build or installation was attempted from the minimal live system. The successful 4 GiB boot and dry-run checks do **not** establish a minimum for a full install; that requires network access and substantially more writable store space and RAM than the no-build dry run. The 90% tmpfs setting is an upper bound, not additional physical RAM. The README and this report were written after the final ISO build and are not embedded in that image; `INSTALLATION.md` is embedded. Physical USB behavior, physical hardware compatibility, Secure Boot, and complete installation from this ISO remain unverified.

The QEMU workspace and raw test artifacts were under `/tmp/nixos-minimal-iso-final-h8CVAN` and are ephemeral. No secrets were included.
