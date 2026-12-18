# Fedora Remix

Fedora Remix: Fedora with Orchard's kernel. Not an official Fedora release.

This is Fedora 45 for Apple devices, built on
[Orchard](https://github.com/OrchardLinux/orchard). It is Fedora's own packages from
Fedora's own signed mirrors, installed with dnf, not a fork. Because it adds software that
is not Fedora's (Orchard's kernel), Fedora's rules make it a
[Fedora Remix](https://fedoraproject.org/wiki/Remix): it carries `generic-release` in place
of `fedora-release`, and the Fedora Remix logo, never the Fedora logo. This is its Base
edition: a headless system, with only what Orchard needs added. It is also an example: a
whole Orchard distribution in one small repository, there to be read and copied.

64-bit devices only: Fedora has no 32-bit ARM version (Fedora 37 ended it). Orchard's list of
systems shows Fedora Remix on a 32-bit device as not available, with that reason.

## What Orchard adds to plain Fedora

- **The kernel, as an rpm package.** The root has no kernel, initramfs or firmware.
  The installer installs Orchard's `linux-orchard-PLATFORM` `.rpm` with
  `rpm -i --nodeps` (release.toml `base = "rpm"`). Its scriptlets run orchard's
  `boot-entries`, which writes the boot entry. The package has no dependencies, so the
  audit checks that the root has every command that script calls.
- **Orchard's dnf repository.** `/etc/yum.repos.d/orchard.repo` lists it
  (`https://github.com/OrchardLinux/packages/releases/download/fedora-aarch64/`), its
  packages signed with `keys/orchardlinux-packages-rpm.asc` (OrchardLinux/packages
  `keys/`, fingerprint `8DA0844AD924D272ED9F375EC7D2699FBC632327`) and its index not
  checked (`repo_gpgcheck=0`), as in Fedora's own repositories. orchard's kernel packages
  own the file from their first install on. The root trusts the key
  as `/etc/pki/rpm-gpg/RPM-GPG-KEY-orchardlinux` and in its rpm database (Fedora's rpm
  checks every package's signature, the kernel package's too). `dnf upgrade` then keeps
  the kernel updated like any other package.
- **USB serial and USB network on every boot.** There is a login on the USB serial
  console (`serial-getty@ttyGS0`). Fedora's OpenSSH is set to keys only, and makes its
  host keys on first boot (Fedora's `sshd-keygen`). systemd-networkd brings up `usb0` at
  172.16.42.1 and hands out .2 by DHCP.
- **Wi-Fi, so updates arrive.** iwd runs on every boot and configures the network itself
  (`EnableNetworkConfiguration`), with systemd-resolved for DNS:
  `iwctl station wlan0 connect NETWORK`.
- **SELinux, as Fedora runs it.** Fedora's targeted policy, enforcing. The installer
  writes the root, the kernel and the account from outside, where no SELinux runs, so they
  come without labels, and the root carries Fedora's mark for that, `/.autorelabel`.
  Fedora's own relabel labels the files in a start of its own and then restarts, and a
  restart takes a tethered Apple device back to iOS. So its generator is masked, the
  first start that runs SELinux starts permissive, `orchard-selinux-relabel` labels every
  file without a restart, and sets `SELINUX=enforcing` for every start after it. A later
  mark (a start without SELinux, `fixfiles onboot`) is handled the same way. Orchard's
  kernel builds SELinux in from
  [OrchardLinux/linux#459](https://github.com/OrchardLinux/linux/pull/459); with an older
  kernel SELinux is off and the relabel waits for a kernel that has it.
- **The Fedora Remix logo on the screen.** The device shows it while the system installs
  (the release's `logo`) and every time it starts (the boot splash,
  `/usr/share/orchard/splash`, which m1n1 paints), until the console takes over
  ([boot/](boot/README.md)).
- **Four small services** (`overlay/`):
  - a hardware check (`orchard-platform`);
  - clearing the boot splash and starting the tty1 console (`orchard-splash`);
  - `orchard-ready`, which writes `/run/orchard-ready` once SSH, the USB network and
    the serial console are up. The installer waits for that file;
  - the one SELinux relabel (`orchard-selinux-relabel`).

The one user is `tablet`, in the `wheel` group (sudo), and the installer sets its
password. Root is locked. The system installs to `/fedora` by default, beside other
systems. Everything else (the kernel, device trees, boot chain, install tools and board
data) comes from the Orchard build the user chooses, not from this repository.

## Keyboards

- **Touch keyboard**: on the console from boot, at the bottom of the screen; the console
  shrinks to fit above it and it turns with the screen. Its own hide key (the keyboard symbol at the end of
  its bottom row) leaves a small tab at the bottom edge; tap the tab to bring it back. The same
  on every device, no hardware button (`sudo orchard-keyboard` does the same from a shell). It is
  Orchard's ([docs/keyboards.md](https://github.com/OrchardLinux/orchard/blob/main/docs/keyboards.md)),
  postmarketOS's buffyboard, and comes with the kernel package. It stays away from a desktop:
  where a display manager is enabled it does not start.
- **Bluetooth keyboard**: `sudo orchard-pair` scans, lists the keyboards found, pairs the one
  you pick (type the code it shows on the keyboard, then Enter) and trusts it, so it connects
  again on every boot. Fedora's BlueZ starts once the kernel finds a controller;
  `bluetoothctl` is there for anything else. Which boards' Bluetooth works: Orchard's device
  data, which the installer shows.
- **USB keyboard**: through Apple's Lightning to USB Camera Adapter (or a USB-C adapter), on
  boards whose USB host works. A plain USB-C-to-Lightning cable cannot power one.

## Build it

Put orchard's launcher on your PATH once (see its
[README](https://github.com/OrchardLinux/orchard#develop)), then, in this checkout:

```sh
orchard build        # the base and artwork if they changed, then a release in out/releases/dev-DATE-TIME, audited
orchard install      # install the last build
ORCHARD_REF=main bash ci/dependencies   # once: orchard's producers and the test tools in .venv/
.venv/bin/python -m unittest discover -s tests
```

The base needs a native ARM64 Podman environment that can run a privileged container
(macOS: `podman machine` on Apple silicon). `orchard build --explain` prints what a build
ran. A build checks the release, but that is not a test on hardware.

## How it is made

| Path | What it is |
| --- | --- |
| `orchard.toml` | makes this checkout an Orchard distribution: its name (`fedora`, the distro its releases record), its build entry, and the parts of orchard it takes (none) |
| `tools/build.py` | the entry `orchard build` runs: the base when its files changed, then the release and its audit |
| `boot/` | the boot artwork: the Fedora Remix logo as the boot splash and the install logo |
| `base/` | `Containerfile` (the digest-pinned Fedora image) and `install-base` (the dnf recipe run in it) |
| `build_base.py` | builds the base: in a privileged Podman container locally, natively as root in CI |
| `overlay/` | the files added to Fedora: systemd units, sshd's keys-only settings, the USB network, iwd, SELinux's first start, the helpers |
| `keys/` | the public key of Orchard's dnf repository |
| `build.py` | assembles the release: the root, its block image, `release.toml` and the index |
| `audit.py` | checks the release it built |
| `snapshot.py` | finds the orchard snapshot and runs its producers as commands |
| `ci/dependencies` | the orchard that CI uses (its producers) |
| `tests/` | the tests, run against orchard `main` |

The build imports none of orchard's Python. It runs orchard's producers as commands
from an orchard snapshot (orchard's
[distribution contract](https://github.com/OrchardLinux/orchard/blob/main/docs/distribution-contract.md)).
`orchard build` passes its own snapshot; this is what `tools/build.py` runs with it:

```sh
python3 build_base.py --output out/base/base.tar.gz
python3 boot/build-artwork.py --output out/artwork
python3 build.py --base out/base/base.tar.gz --base-receipt out/base/base.tar.gz.json \
  --artwork out/artwork --orchard "$ORCHARD" --version VERSION --output out/releases/VERSION
python3 audit.py out/releases/VERSION --orchard "$ORCHARD"
```

1. **Base.** `build_base.py` runs `base/install-base` in the pinned Fedora image. That
   script installs Fedora 45 for aarch64 from Fedora's signed mirrors with
   `dnf --installroot` into `/fedroot`, with a fresh `/proc` and four `/dev` nodes for the
   packages' scripts, never a bind of the outside ones. The result has no kernel, no SSH
   host keys and an empty machine ID, and it has the user `tablet`. Package versions are
   recorded in `/etc/fedora-packages.lock`. The base is kept in `out/components/` and
   rebuilt only when its files change.
2. **Artwork.** `boot/build-artwork.py` renders the Fedora Remix logo (`boot/artwork/`)
   into the boot splash and m1n1's logo. It needs `rsvg-convert`, and is kept in
   `out/components/` like the base.
3. **Release.** `build.py` puts the base, `overlay/`, the splash and Orchard's dnf
   repository and key into one root archive. It makes that archive the block image the
   installer writes (`orchard.image.root_image`), then writes `release.toml` and the
   `index.toml` that pins it. `release.toml` holds the root, `base = "rpm"`,
   `default_root = "/fedora"`, the account and the logo (`logo.bin`, beside it).
4. **Audit.** `audit.py` reads the root without extracting it on the host. It checks
   what every boot and the install need: systemd, the USB serial console, SSH, the USB
   network, iwd, SELinux's policy and its first-start relabel, Orchard's dnf repository
   and key, the one user in `wheel`, the splash and the logo, `generic-release` and no
   Fedora branding, no kernel and no private state.

## Start your own distribution

Click **Use this template** on GitHub, or copy this repository. Give `orchard.toml` a
new `name`, then change `base/install-base` and `overlay/`. Keep what every Orchard
system needs, which the audit checks:
- the kernel package's way in (here `rpm` and the commands of `boot-entries`);
- Orchard's package repository and its key;
- a login on the USB serial console, SSH, and the USB network;
- the ready file the installer waits for.

Orchard's [distribution contract](https://github.com/OrchardLinux/orchard/blob/main/docs/distribution-contract.md)
says what a release must contain. The other standard distributions are
[Debian](https://github.com/OrchardLinux/debian),
[Minimal Alpine](https://github.com/OrchardLinux/alpine) and
[Omarchy A](https://github.com/OrchardLinux/omarchy-a).

## Releases

`.github/workflows/tests.yml` runs the tests on pull requests and `main`.
`.github/workflows/release.yml` builds a release for every tag `vX.Y.Z` and for manual
dispatches, for aarch64 only:
- the base is built natively on Linux ARM64 (`skopeo`/`umoci` and a chroot, the same
  recipe as locally);
- then the release is built, audited and published with `orchard.image.publish`;
- every asset is attested, and the attestation bundle `fedora-build.sigstore.jsonl`
  is kept beside the assets;
- a tag makes a **draft** release titled "Fedora Remix X.Y.Z".

Publishing needs an orchard whose `orchard.image.publish` takes `--repository` and
`--distro fedora`, and installing needs an orchard whose installer knows `base = "rpm"`.

## License

See [LICENSE](LICENSE) and [NOTICE](NOTICE). Fedora and the Fedora Remix design are
trademarks of Red Hat, Inc.; this is a Fedora Remix, not an official Fedora release, and no
endorsement is implied. The boot artwork is the Fedora Remix logo by the Fedora Design Team
(CC-BY-SA 4.0), used unchanged under Fedora's
[secondary trademark usage guidelines](https://fedoraproject.org/wiki/Legal:Secondary_trademark_usage_guidelines),
see `boot/artwork/source.json`.
