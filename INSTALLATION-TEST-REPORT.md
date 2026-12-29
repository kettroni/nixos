# Measured current ISO installation — December 29, 2026

## Summary

A complete real installer run on a fresh 48 GiB QEMU disk successfully installed and booted the exact `personal-desktop` host. The measured end-to-end interval was **6m55s (415.037 seconds)**, and measured guest filesystem use after installation was **7.330 GiB**. This is one virtual-machine run, not a physical-desktop or Secure Boot test.

- ISO: `/home/kettroni/nixos/result-base/iso/nixos-25.11.20251117.89c2b23-x86_64-linux.iso`
- SHA-256: `d6f1ebab1a2d243f5c4019f987f910ef2a8d8478afbbdab079830efb35d974a3`
- ISO size: 2,919,235,584 bytes
- Source checkout `HEAD` at test time: `c5219931a9525e12fd3930778774a723f0e1e8f0`
- The ISO embedded the then-current, uncommitted updated `INSTALLATION.md`. This report and its README link were written after the run and are not embedded in that ISO.

## Test setup and boundaries

The host was an Intel Core i5-6300U @ 2.40 GHz machine with 7.64 GiB RAM. The guest used QEMU 10.1.2 with KVM, 2 vCPUs, 4096 MiB RAM, UEFI, and a fresh 48 GiB qcow2 disk. The guest had no host store, host mount, shared directory, or credentials forwarded. It used the default NAT network and online cache access. Existing content in the ISO's store was reused, so this was not a cold-cache benchmark.

An ordinary UEFI ISO smoke boot, without attaching a disk, showed the desktop between 30.610 and 61.025 seconds; **Super+Enter** was verified. The manually observed live-session ready point was 163.829 seconds and is not a boot-time measurement.

The timed installation used the kernel and initrd extracted from this same ISO for diagnostic serial output. The installed system was subsequently booted via its installed EFI loader with a temporary serial option, without the ISO. These are distinct boot paths.

## Timings

| Interval | Seconds | Meaning |
| --- | ---: | --- |
| Diagnostic live shell | 25.146 | Time to live shell in the diagnostic boot |
| Build through erase prompt | 145.748 | Build accepted to erase prompt |
| Erase through success | 269.179 | Erase and backup confirmations through success; includes automated password entry, LUKS formatting, copy, and boot setup |
| Overall installation | **415.037** | Build acceptance through successful installation |
| Installed start to serial login | 34.075 | VM start through automated unlock and successful serial login |
| systemd startup accounting | 12.328 | 5.633 s kernel plus 6.695 s userspace; not full wall-clock boot time |

This was one run, without a distribution or repeatability estimate. The intervals exclude USB creation, backup time, user thinking time, and WLAN setup. Real desktop timings are unknown. **6m55s is an observed baseline, not a guarantee.**

## Storage measurements

| Measurement | Bytes | Approximate size | Interpretation |
| --- | ---: | ---: | --- |
| Root filesystem used (`df`) | 7,842,783,232 | 7.304 GiB | Filesystem usage |
| EFI filesystem used (`df`) | 27,836,416 | 26.55 MiB | EFI usage |
| Total filesystem used | 7,870,619,648 | **7.330 GiB** | Root plus EFI; not root plus `/nix/store` |
| `/nix/store` (`du`) | 7,801,704,448 | 7.266 GiB | Subset of root usage |
| System closure | 7,105,683,992 | 6.618 GiB | 1,530 paths; logical closure size, not filesystem usage |
| Checkout | 6,225,920 | 5.94 MiB | Installed repository checkout |
| `/var/log` | 21,008,384 | 20.04 MiB | Log directory |

Root filesystem size was 49,332,047,872 bytes (45.944 GiB), with 38,950,137,856 bytes (36.272 GiB) available. The raw virtual disk was 48 GiB. Filesystem sizes differ due to metadata, EFI/LUKS layout, and reserved root blocks; size is not equal to used plus available. The qcow2 allocated 9,004,548,096 bytes (8.386 GiB) on the host. That allocation is not guest file usage; its virtual capacity is sparse 48 GiB. The installer was given the whole disk; that is not a usage measurement.

No personal data or additional generations had been added. The installer's 32 GiB floor, or closure plus 11 GiB, was not tested against a smaller physical drive. **64 GiB or more is a reasonable headroom judgment, not a guarantee.**

## Network, live store, and memory

Guest interface `enp0s2` counters from before build through success: RX 760,443,766 bytes (725.216 MiB), TX 1,182,336 bytes (1.128 MiB). These approximate counters include protocol and unrelated traffic; they are not exact download sizes. The live store writable overlay was 1,007,169,536 bytes (0.938 GiB) after install and is not the full installed size.

The guest was allocated 4 GiB; guest-visible memory was 4,070,113,280 bytes. After serial login, idle with the display manager active, guest used memory was 482,938,880 bytes (about 460.57 MiB) and available memory was 3,587,174,400 bytes (about 3.341 GiB). This was **not** an interactive GUI-user or application workload measurement.

QEMU host peak memory was 4.098 GiB during the live phase and 1.549 GiB during the installed phase. These are QEMU process-resident-memory measurements, including resident guest memory and emulation overhead; they are not measurements of guest-used peak memory. Minimum host available memory observed was 1.907 GiB. No guest peak-RAM sampling was performed; successful installation with 4 GiB does not establish a universal minimum.

Sampled QEMU CPU time was 756.84 CPU-seconds during the live phase and 59.46 CPU-seconds during the installed phase. These totals sum process threads and are not wall-clock durations; sampling was approximately every two seconds.

Optional I/O counters: live phase read 2.361 GiB and wrote 9.171 GiB; installed phase read 390.2 MiB and wrote 21 MiB. These are I/O totals, not disk footprint.

## Verification performed

- QMP backend isolation was checked.
- Dry-run selection covered the sole blank disk and existing/new host paths; a bad `BUILD` confirmation was rejected without writes.
- The target build completed before erase. The real installation was `personal-desktop`.
- Encrypted installation and EFI boot without the ISO succeeded; serial login succeeded.
- Sudo authentication succeeded; password hash was detected with UID 0 and mode 0600.
- Detected hardware was saved; checkout was present; host alias was correct; local Git `HEAD` was checked and there were no remotes.
- Updated installation guide was present in the live image and installed checkout.
- Home Manager succeeded, display manager was active, and there were no failed units.
- Live graphical smoke test passed. An installed graphical-session login was not tested.
- Physical hardware, Secure Boot, GPU, Wi-Fi, audio, and suspend were not tested.
- A `metrics-workstation` new-host dry run was performed only; it was not the actual install target.

## Harness setup note

An initial smoke startup failed because a copied writable firmware template had mode 444. Permissions were corrected on the **new test variables**, followed by a clean successful smoke test. This was harness setup, not an ISO installation failure, and is not included in the timings. No code workaround or product change was made.

All VMs were shut down. No physical disk was attached to a guest or repartitioned; host writes were limited to test artifacts and documentation. Evidence was collected under `/tmp/nixos-install-metrics-ewUBY9`, including `events.jsonl`, `timing-summary.json`, `host-samples.jsonl`, `final-qemu-img-info.json`, `guest-metrics/`, `install-serial.log`, and `smoke-attempt2` screenshots. `/tmp` evidence may be cleaned. The retained qcow2 consumes 8.386 GiB of host storage. No passwords are included here.

## Practical verdict

The measured VM baseline is **7.330 GiB used and 6m55s for a successful full install**, replacing the earlier unmeasured 10–20 GiB installation-size estimate. Future generations, applications, and personal data will increase storage use. Physical-hardware behavior and Secure Boot remain unverified; this result does not guarantee another machine's install time, storage use, or compatibility.
