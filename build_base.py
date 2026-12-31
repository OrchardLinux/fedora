#!/usr/bin/env python3
"""Build Fedora's base from Fedora's signed mirrors: Podman locally, native OCI/chroot in CI.

base/install-base runs dnf --installroot in the digest-pinned Fedora image of base/Containerfile
and leaves Fedora 45 for aarch64 in /fedroot. It mounts a fresh /proc in that root and makes four
/dev nodes for the packages' scripts, so the recipe runs privileged: in a privileged container
locally, natively as root in a chroot in CI.
"""
import argparse
import gzip
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import stat
import subprocess
import tempfile

from snapshot import sha

PROJECT = Path(__file__).resolve().parent
RECIPE = PROJECT / 'base'
# The public key of Orchard's dnf repository, which the recipe imports into the root's rpm database:
# Fedora's rpm checks every package's signature (%_pkgverify_level all), the kernel package's too.
KEY = PROJECT / 'keys/orchardlinux-packages-rpm.asc'
# Where the recipe leaves the root inside the build image.
ROOT = '/fedroot'
# The root as a tar, with the file capabilities its packages set (shadow's newuidmap and newgidmap,
# ...): rpm wrote them as security.capability, which tar keeps only when asked, in a POSIX archive.
# Only those: the build host's SELinux labels have no place in the root. No per-file atime, ctime or
# sub-second mtime records, so the archive is otherwise as before.
EXPORT = ['tar', '--numeric-owner', '--one-file-system', '--format=posix',
          '--pax-option=delete=atime,delete=ctime,delete=mtime', '--xattrs', '--xattrs-include=security.capability']
# Per userspace architecture: the receipt's description. 64-bit only: Fedora has no 32-bit ARM
# version (Fedora 37 ended it).
ARCHITECTURES = {'aarch64': 'Fedora 45 aarch64 by dnf --installroot, signed Fedora mirrors'}


def pinned(recipe):
    """The one digest-pinned image RECIPE's Containerfile starts FROM."""
    matches = re.findall(r'^FROM (\S+@sha256:[0-9a-f]{64})$', (recipe / 'Containerfile').read_text(), re.MULTILINE)
    if len(matches) != 1:
        raise ValueError('Expected one digest-pinned base image')
    return matches[0]


def native_root(work):
    if os.geteuid() != 0 or platform.system() != 'Linux' or platform.machine() not in ('aarch64', 'arm64'):
        raise ValueError('Native base builds require Linux ARM64 as root')
    for tool in ('skopeo', 'umoci', 'chroot', 'tar', 'mount', 'umount'):
        if not shutil.which(tool):
            raise ValueError('Missing native base tool: ' + tool)
    image = pinned(RECIPE)
    oci = str(work / 'oci') + ':base'
    subprocess.run(['skopeo', 'copy', '--override-arch', 'arm64', 'docker://' + image, 'oci:' + oci], check=True)
    subprocess.run(['umoci', 'unpack', '--image', oci, str(work / 'bundle')], check=True)
    root = work / 'bundle/rootfs'
    resolver = root / 'etc/resolv.conf'
    backup = work / 'resolv.conf'
    present = resolver.exists() or resolver.is_symlink()
    if present:
        resolver.rename(backup)
    mounted = []
    try:
        resolver.write_bytes(Path('/etc/resolv.conf').read_bytes())
        # Match a build container's pseudo-filesystems without exposing host
        # block devices. These mounts are retired before the public tar export.
        # /proc is writable, as in a container: once selinux-policy is in the root,
        # systemd-sysusers labels the files it writes there (/proc/self/attr/fscreate),
        # which a read-only /proc refuses with EROFS.
        for name, filesystem, options in (('dev', 'tmpfs', 'mode=755,nosuid,noexec'),
                                           ('proc', 'proc', 'nosuid,nodev,noexec'),
                                           ('sys', 'sysfs', 'ro,nosuid,nodev,noexec')):
            target = root / name
            target.mkdir(exist_ok=True)
            subprocess.run(['mount', '-t', filesystem, '-o', options, filesystem, str(target)], check=True)
            mounted.append(target)
        for name, minor in (('null', 3), ('zero', 5), ('random', 8), ('urandom', 9)):
            os.mknod(root / 'dev' / name, stat.S_IFCHR | 0o666, os.makedev(1, minor))
        subprocess.run(['chroot', str(root), '/bin/sh', '-ec',
                        recipe()], check=True)
    finally:
        try:
            errors = []
            for target in reversed(mounted):
                try:
                    subprocess.run(['umount', str(target)], check=True)
                except subprocess.CalledProcessError as error:
                    errors.append(error)
            if errors:
                raise RuntimeError('Failed to retire native base mounts') from errors[0]
        finally:
            resolver.unlink(missing_ok=True)
            if present:
                backup.rename(resolver)
    return root / ROOT.lstrip('/'), image


def recipe():
    """base/install-base, with Orchard's key handed to it as the file ORCHARD_KEY names."""
    key = KEY.read_text()
    if not key.startswith('-----BEGIN PGP PUBLIC KEY BLOCK-----') or 'ORCHARD_KEY_END' in key:
        raise ValueError('keys/orchardlinux-packages-rpm.asc is not an armored public key')
    return ("ORCHARD_KEY=/tmp/orchardlinux-packages-rpm.asc\ncat > \"$ORCHARD_KEY\" <<'ORCHARD_KEY_END'\n" + key +
            'ORCHARD_KEY_END\n' + (RECIPE / 'install-base').read_text())


def export(command, path):
    with path.open('xb') as raw, gzip.GzipFile(fileobj=raw, filename='', mode='wb', mtime=0, compresslevel=1) as compressed:
        process = subprocess.Popen(command, stdout=subprocess.PIPE)
        try:
            while chunk := process.stdout.read(1048576):
                compressed.write(chunk)
        finally:
            process.stdout.close()
            result = process.wait()
        if result:
            raise RuntimeError('Base export failed')


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--native', action='store_true', help='use pinned OCI extraction and native chroot, without Podman')
    parser.add_argument('--arch', choices=sorted(ARCHITECTURES), default='aarch64', help='userspace architecture')
    args = parser.parse_args()
    receipt = args.output.with_suffix(args.output.suffix + '.json')
    if args.output.exists() or args.output.is_symlink() or receipt.exists() or receipt.is_symlink():
        parser.error('Choose a new base output path')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent, prefix='.fedora-base-') as temp:
        work = Path(temp)
        if args.native:
            root, image = native_root(work)
            command = [*EXPORT, '-C', str(root), '-cf', '-', '.']
        else:
            # The pinned image runs the recipe and hands only the root it made out, as a tar on
            # stdout (the recipe's own output goes to stderr). Its mounts stay in the container.
            image = pinned(RECIPE)
            script = ('exec 3>&1 1>&2\n' + recipe() +
                      f'\n{shlex.join(EXPORT)} -C {ROOT} -cf - . >&3\n')
            # The pinned digest names Fedora's multi-architecture image: the platform picks arm64 from
            # it, whichever variant of it the host's image store happens to hold.
            command = ['podman', 'run', '--rm', '--privileged', '--platform', 'linux/arm64', image,
                       '/bin/sh', '-ec', script]
        path = work / 'base.tar.gz'
        export(command, path)
        record = {'bytes': path.stat().st_size, 'sha256': sha(path), 'container_image': image,
                  'architecture': args.arch, 'system': 'fedora',
                  'containerfile_sha256': sha(RECIPE / 'Containerfile'),
                  'install_recipe_sha256': sha(RECIPE / 'install-base'), 'key_sha256': sha(KEY),
                  'base': ARCHITECTURES[args.arch]}
        os.rename(path, args.output)
        receipt.write_text(json.dumps(record, indent=2) + '\n')
    print('Base exported:', args.output)


if __name__ == '__main__':
    main()
