#!/usr/bin/env python3
"""Audit Fedora Remix's root and its release manifest without extracting links on the host."""
import argparse
import json
from pathlib import Path, PurePosixPath
import struct
import tarfile
import tomllib

from snapshot import root as orchard_root, sha

HARDWARE = None  # the orchard snapshot; main() sets it, else orchard_root() finds it

# The release is only its root: orchard's parts come from the orchard build the user chooses.
ORCHARDS = {'platforms', 'install_tools', 'pongo', 'm1n1', 'cascadia', 'board_data'}
# Per root architecture: its ELF class and machine.
ARCHITECTURES = {'aarch64': {'class': 2, 'machine': 183}}


def check_elf_arch(data, arch):
    """An ELF file of the root is of the root's architecture."""
    if data[:4] != b'\x7fELF':
        return False
    target = ARCHITECTURES[arch]
    assert data[4] == target['class'] and struct.unpack_from('<H', data, 18)[0] == target['machine']
    return True


def audit(directory):
    manifest = tomllib.loads((directory / 'release.toml').read_text())
    assert manifest['schema'] == 2 and manifest['distro'] == 'fedora' and manifest['name'] == 'Fedora Remix'
    return audit_fedora(directory, manifest)


# Orchard's dnf repository (OrchardLinux/packages: its index in the release fedora-aarch64/repodata,
# its packages in fedora-aarch64-rpms) and its key, as the Fedora contract writes them.
ORCHARD_REPO = ('[orchard]\nname=Orchard packages\n'
                'baseurl=https://github.com/OrchardLinux/packages/releases/download/fedora-aarch64/\n'
                'gpgcheck=1\nrepo_gpgcheck=0\ngpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-orchardlinux\n')
KEY_PATH = 'etc/pki/rpm-gpg/RPM-GPG-KEY-orchardlinux'
# Its fingerprint (OrchardLinux/packages docs/signing.md): imported in the root's rpm database, whose
# rpm checks every package's signature, the kernel package's too.
KEY_FINGERPRINT = '8da0844ad924d272ed9f375ec7d2699fbc632327'
LOADERS = {'aarch64': 'usr/lib/ld-linux-aarch64.so.1'}
WANTS = 'etc/systemd/system/'
# m1n1's custom logo (release.toml's logo): RGBA on black, 256x256 then 128x128.
LOGO_MAGIC, LOGO_BYTES = b'm1n1_logo_256128', 16 + (256 * 256 + 128 * 128) * 4
PROJECT = Path(__file__).resolve().parent
# What orchard's boot-entries (boot/initramfs/install/boot-entries) runs, besides shell built-ins,
# and rpm, which installs the kernel package whose scripts call it.
BOOT_ENTRIES_COMMANDS = ('sh', 'awk', 'tr', 'cat', 'cp', 'mv', 'rm', 'mkdir', 'rmdir', 'od', 'dd', 'cmp',
                         'sha256sum', 'wc', 'head', 'sort', 'sync', 'printf', 'uname', 'mount', 'rpm')
# Fedora's packages the system and the install need (etc/fedora-packages.lock, from the rpm database).
PACKAGES = ('generic-release', 'systemd', 'systemd-networkd', 'systemd-resolved', 'openssh-server', 'iwd', 'bluez',
            'sudo', 'rpm', 'dnf5', 'python3', 'e2fsprogs', 'dosfstools', 'shadow-utils', 'selinux-policy-targeted',
            'policycoreutils')
# A Fedora Remix carries no Fedora branding packages (https://fedoraproject.org/wiki/Remix), and
# no kernel: orchard's kernel package brings its own.
FORBIDDEN_PACKAGES = ('fedora-release', 'fedora-logos', 'kernel', 'linux-firmware', 'dracut')


def audit_fedora(directory, manifest):
    """Fedora's root: Fedora's packages, systemd, SSH, the USB serial console and Wi-Fi on every boot."""
    record = json.loads((directory / 'rootfs.json').read_text())
    arch = record['architecture']
    rootfile = directory / 'rootfs.tar.gz'
    assert rootfile.stat().st_size == record['bytes'] and sha(rootfile) == record['sha256']
    assert manifest['architecture'] == arch == 'aarch64' and not ORCHARDS & manifest.keys()
    assert manifest['install']['base'] == 'rpm' and manifest['install']['ready'] == '/run/orchard-ready'
    assert manifest['install']['default_root'] == '/fedora'
    assert manifest['install']['account'] == {'user': 'tablet', 'password': True, 'pin': False,
                                              'passwordless_sudo': False}
    for row in (manifest['root'], manifest['root']['map'], manifest['logo']):
        path = directory / row['file']
        assert path.stat().st_size == row['bytes'] and sha(path) == row['sha256'], row['file']
    # The Fedora Remix logo, which orchard's m1n1 shows while the system installs.
    logo = (directory / manifest['logo']['file']).read_bytes()
    assert logo.startswith(LOGO_MAGIC) and len(logo) == LOGO_BYTES, 'the logo is m1n1_logo_256128'
    entries = {}
    size = elf_files = 0
    with tarfile.open(rootfile, 'r|gz') as archive:
        for m in archive:
            assert m.name not in entries
            assert not m.name.startswith('/') and '..' not in PurePosixPath(m.name).parts
            assert m.isfile() or m.isdir() or m.issym() or m.islnk(), m.name
            # Fedora's own system accounts own a few files; the one user owns only its home.
            home = m.name == 'home/tablet' or m.name.startswith('home/tablet/')
            assert (m.uid < 1000 and m.gid < 1000) or (home and (m.uid, m.gid) == (1000, 1000)), m.name
            # No kernel, modules or initramfs generator: orchard's kernel package brings its own.
            assert not m.name.startswith(('usr/lib/modules/', 'boot/vmlinuz', 'boot/initramfs', 'etc/dracut',
                                          'etc/ssh/ssh_host_', 'root/.ssh/', 'home/tablet/.ssh')), m.name
            data = archive.extractfile(m).read() if m.isfile() else None
            if data is not None:
                elf_files += check_elf_arch(data, arch)
            entries[m.name] = (data, m.mode, m.linkname)
            size += m.size
    assert len(entries) == record['members'] and size == record['expanded_bytes']
    # Merged /usr, and since Fedora 42 /usr/sbin merged into /usr/bin: every command is in usr/bin.
    for name, target in (('lib', 'usr/lib'), ('bin', 'usr/bin'), ('sbin', 'usr/sbin'), ('usr/sbin', 'bin')):
        assert entries[name][2] == target, name
    assert entries['usr/bin/init'][2].endswith('lib/systemd/systemd')
    loader = LOADERS[arch]
    assert entries[loader][2] or entries[loader][0].startswith(b'\x7fELF')
    assert 'VERSION_ID=45\n' in entries['usr/lib/os-release'][0].decode(), 'Fedora 45'
    # The system names itself Fedora Remix (generic-release's file names a "Generic" system), and rpm
    # keeps that file (its _netsharedpath) when generic-release is updated.
    release = entries['etc/os-release'][0].decode()
    assert 'NAME="Fedora Remix"\n' in release and 'VERSION_ID=45\n' in release and 'ID_LIKE=fedora\n' in release
    assert '%_netsharedpath /etc/os-release' in entries['usr/lib/rpm/macros.d/macros.orchard'][0].decode()
    # rpm: the installer installs orchard's kernel .rpm with it, and reads its database.
    assert 'usr/bin/rpm' in entries and 'usr/lib/sysimage/rpm/rpmdb.sqlite' in entries
    lock = entries['etc/fedora-packages.lock'][0].decode().splitlines()
    installed = {line.split()[0] for line in lock}
    for package in PACKAGES:
        assert package in installed, package
    for package in installed:
        assert not package.startswith(FORBIDDEN_PACKAGES), package
    # Fedora's own repositories, which dnf updates the system from (fedora-repos, dnf5's distribution
    # repositories).
    assert b'[fedora]' in entries['usr/share/dnf5/repos.d/fedora.repo'][0]
    assert b'[updates]' in entries['usr/share/dnf5/repos.d/fedora-updates.repo'][0]
    # The installed system keeps getting orchard's kernel package from Orchard's dnf repository ...
    assert entries['etc/yum.repos.d/orchard.repo'][0].decode() == ORCHARD_REPO
    # ... signed with the key the root trusts (OrchardLinux/packages keys/orchardlinux-packages-rpm.asc).
    key = entries[KEY_PATH][0]
    assert key == (PROJECT / 'keys/orchardlinux-packages-rpm.asc').read_bytes()
    assert key.startswith(b'-----BEGIN PGP PUBLIC KEY BLOCK-----')
    assert 'gpg-pubkey' in installed and any(line.startswith(f'gpg-pubkey 0:{KEY_FINGERPRINT}-') for line in lock), \
        "Orchard's key is not in the root's rpm database"
    # What the kernel .rpm needs at install: rpm -i --nodeps, and its scripts run orchard's
    # boot-entries (POSIX sh), which calls these.
    for name in BOOT_ENTRIES_COMMANDS:
        assert 'usr/bin/' + name in entries, name
    # The buttons (Power: lock and screen off; Power or Home: screen on; volume) are orchard's
    # platform service: the kernel package brings orchard-buttons and its generator enables it
    # on every boot. The root has no copy of its own, never masks it, and has loginctl for the lock.
    assert not [name for name in entries if 'orchard-buttons' in name], 'orchard-buttons belongs to the kernel package'
    assert 'usr/bin/loginctl' in entries
    # Every boot is reachable over USB: a serial console login, SSH and the USB network.
    assert entries[WANTS + 'getty.target.wants/serial-getty@ttyGS0.service'][2].endswith(
        'lib/systemd/system/serial-getty@.service')
    assert entries[WANTS + 'multi-user.target.wants/sshd.service'][2].endswith('lib/systemd/system/sshd.service')
    assert entries[WANTS + 'multi-user.target.wants/systemd-networkd.service'][2].endswith(
        'lib/systemd/system/systemd-networkd.service')
    usb_network = entries['usr/lib/systemd/network/50-orchard-usb.network'][0]
    assert b'Name=usb0' in usb_network
    # Its one DHCP address is never held by a stored lease for a gadget MAC that is gone.
    assert b'\nPersistLeases=no\n' in usb_network
    assert b'Restart=always' in entries['usr/lib/systemd/system/sshd.service.d/orchard.conf'][0]
    assert b'PasswordAuthentication no' in entries['etc/ssh/sshd_config.d/10-orchard.conf'][0]
    # Wi-Fi, so updates arrive: iwd configures the network and hands DNS to systemd-resolved.
    assert entries[WANTS + 'multi-user.target.wants/iwd.service'][2].endswith('lib/systemd/system/iwd.service')
    assert entries[WANTS + 'sysinit.target.wants/systemd-resolved.service'][2].endswith(
        'lib/systemd/system/systemd-resolved.service')
    iwd = entries['etc/iwd/main.conf'][0].decode()
    assert 'EnableNetworkConfiguration=true' in iwd and 'NameResolvingService=systemd' in iwd
    assert entries['etc/resolv.conf'][2] == '../run/systemd/resolve/stub-resolv.conf'
    assert 'usr/libexec/iwd' in entries
    # Bluetooth keyboards: BlueZ, started once the kernel registers a controller (bluetooth.target),
    # with bluetoothctl for orchard's orchard-pair, which the kernel package brings.
    assert entries[WANTS + 'bluetooth.target.wants/bluetooth.service'][2].endswith('lib/systemd/system/bluetooth.service')
    assert 'usr/libexec/bluetooth/bluetoothd' in entries and 'usr/bin/bluetoothctl' in entries
    # The console's touch keyboard is orchard's platform service too: no copy, no mask, no display manager.
    assert not [name for name in entries if 'orchard-keyboard' in name], 'orchard-keyboard belongs to the kernel package'
    assert WANTS + 'display-manager.service' not in entries
    for unit in ('orchard-platform.service', 'orchard-splash.service', 'orchard-ready.service',
                 'orchard-selinux-relabel.service'):
        assert entries[WANTS + 'multi-user.target.wants/' + unit][2] == '/usr/lib/systemd/system/' + unit
    # SELinux: Fedora's targeted policy. The root labels its files on its first start with SELinux
    # (orchard-selinux-relabel, on Fedora's mark /.autorelabel), in permissive mode, without the
    # restart of Fedora's own relabel (its generator masked), and enforces from then on.
    selinux = entries['etc/selinux/config'][0].decode()
    assert 'SELINUX=permissive\n' in selinux and 'SELINUXTYPE=targeted\n' in selinux
    assert entries['.autorelabel'][0] == b''
    assert entries['etc/systemd/system-generators/selinux-autorelabel-generator.sh'][2] == '/dev/null'
    relabel = entries['usr/libexec/orchard-selinux-relabel'][0]
    assert b'restorecon -R -F -x /' in relabel and b's/^SELINUX=.*/SELINUX=enforcing/' in relabel
    unit = entries['usr/lib/systemd/system/orchard-selinux-relabel.service'][0]
    assert b'ConditionSecurity=selinux\n' in unit and b'ConditionPathExists=/.autorelabel\n' in unit
    assert b'mark=/.autorelabel' in relabel
    assert 'etc/selinux/targeted/policy' in entries and 'usr/bin/restorecon' in entries
    # resize2fs, fsck.vfat, chpasswd, openssl and python3: what the install finish step runs in the root.
    for name in ('usr/bin/resize2fs', 'usr/bin/fsck.vfat', 'usr/bin/chpasswd', 'usr/bin/openssl',
                 'usr/bin/python3', 'usr/bin/sshd', 'usr/libexec/orchard-ready', 'usr/libexec/orchard-check-platform',
                 'usr/libexec/orchard-clear-splash', 'usr/libexec/orchard-console',
                 'usr/libexec/orchard-selinux-relabel'):
        assert name in entries, name
    for name in ('usr/libexec/orchard-ready', 'usr/libexec/orchard-check-platform',
                 'usr/libexec/orchard-selinux-relabel'):
        assert entries[name][1] & 0o111, name
    # Root is locked; the one user gets its password at install, and sudo through wheel.
    shadow = entries['etc/shadow'][0].decode().splitlines()
    assert any(row.startswith(('root:*', 'root:!')) for row in shadow)
    assert any(row.startswith(('tablet:!', 'tablet:*')) for row in shadow)
    assert entries['etc/shadow'][1] & 0o007 == 0
    assert entries['etc/machine-id'][0] == b''
    groups = {row.split(':')[0]: row.split(':')[3].split(',') for row in entries['etc/group'][0].decode().splitlines()}
    assert 'tablet' in groups['wheel']
    assert b'\n%wheel\tALL=(ALL)\tALL\n' in entries['etc/sudoers'][0]
    # The boot splash m1n1 paints when the system starts (orchard docs/boot-contract.md, Splash):
    # OSPL, width and height, then XRGB8888 pixels.
    splash = entries['usr/share/orchard/splash'][0]
    width, height = struct.unpack_from('<II', splash, 4)
    assert splash[:4] == b'OSPL' and 0 < width <= 2048 and 0 < height <= 2048
    assert len(splash) == 12 + width * height * 4, 'the boot splash'
    assert json.loads(entries['etc/orchard/release.json'][0])['release'] == record['release']
    users = [line.split(':') for line in entries['etc/passwd'][0].decode().splitlines()]
    assert [row[0] for row in users if 1000 <= int(row[2]) < 60000] == ['tablet']
    return {'system': 'fedora', 'architecture': arch, 'elf_files': elf_files,
            'root_sha256': record['sha256'], 'root_bytes': record['bytes'],
            'expanded_bytes': size, 'root_members': len(entries), 'splash': [width, height],
            'fedora_version': 45, 'packages': len(installed),
            'init': 'systemd', 'libc': 'glibc', 'compression': 'gzip', 'selinux': 'targeted',
            'physical_device_operations_performed': False, 'hardware_validated': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--orchard', type=Path, help='orchard snapshot (default: ORCHARD_CHECKOUT, then .orchard)')
    args = parser.parse_args()
    HARDWARE = orchard_root(args.orchard)
    result = audit(args.directory)
    (args.directory / 'audit.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))
