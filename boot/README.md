# Fedora Remix's boot artwork

The device shows the Fedora Remix logo twice: while the system installs and every time it
starts. Orchard supplies the kernel, the boot chain and m1n1; this directory supplies only
the picture, as data for orchard's m1n1. It is the Fedora Remix logo, never the Fedora logo:
this system is Fedora with Orchard's kernel, so Fedora's rules make it a Fedora Remix.

## Artwork

`artwork/upstream-fedora-remix.svg` is the Fedora Remix logo exactly as the Fedora Design
Team publishes it (`fedora_remix.svg` in
[fedora-project-logos](https://gitlab.com/fedora/design/team/logos/fedora-project-logos));
`artwork/source.json` records its URL, sha256, license and the trademark rules. It is used
unchanged: its square canvas, its blue `#51a2da` and white, its proportions.

The file is under CC-BY-SA 4.0 (that repository's LICENSE). Fedora and the Fedora Remix design
are trademarks of Red Hat, Inc. Fedora's
[secondary trademark usage guidelines](https://fedoraproject.org/wiki/Legal:Secondary_trademark_usage_guidelines)
let the design "be used without permission to mark content that is derived in part from
Fedora", as long as its colours, layout and proportions stay as they are and it is not shown
on a similarly coloured background (here: on black). This is not an official Fedora release,
and no endorsement is implied.

## What is made from it

`build-artwork.py --output DIR` makes two files, the logo centred on black:

- `DIR/splash`: orchard's boot splash (orchard `docs/boot-contract.md`, Splash), at the
  size in `artwork/presentation.json` (400 pixels). The root carries it as
  `/usr/share/orchard/splash`; orchard's `boot-entries` copies it beside each boot entry,
  and m1n1 paints it when the entry starts, before the kernel.
- `DIR/logo.bin`: m1n1's custom logo (`m1n1_logo_256128`: RGBA on black, 256×256 then
  128×128). `build.py` puts it in the release as its `logo`; the installer hands it to
  orchard's m1n1, which shows it while the system installs.

`generate-logo.py` renders the logo with `rsvg-convert` (the only tool it needs) and
flattens it on black; `splash.py` writes the splash format. `tools/build.py` (the
`orchard build` entry) builds the artwork as a component kept in `out/components/artwork/`,
rebuilt only when these files change.

## Clearing the splash

The splash stays until the system draws over it. `orchard-splash.service` runs
`orchard-clear-splash` (black, within the framebuffer it finds) and then
`orchard-console` on tty1, once the system is up.
