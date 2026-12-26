Name:           phonelink-desktop
Version:        1.0.0
Release:        1%{?dist}
Summary:        Private local Wi-Fi Android companion for Fedora GNOME/Wayland

License:        MIT
URL:            https://github.com/ZaidaMuzaky/PhoneLink
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch

BuildRequires:  python3-devel
BuildRequires:  desktop-file-utils

Requires:       python3 >= 3.12
Requires:       python3-gobject
Requires:       gtk4
Requires:       libadwaita
Requires:       gstreamer1-plugin-gtk4
Requires:       gstreamer1-plugin-openh264
Requires:       python3-cryptography
Requires:       python3-qrcode
Requires:       avahi-tools

%description
PhoneLink connects your Android phone to Fedora Workstation over encrypted
local Wi-Fi (TLS 1.3 mutual TLS) with zero cloud relays and zero ADB
dependency. Features live notifications with inline reply, Now Playing media
controls, H.264 screen mirroring with remote touch/keyboard input, dual-SIM
SMS and contacts, phone calls with native PipeWire Bluetooth HFP audio,
photos browsing, fast file transfers, and shared text/image clipboard.

%prep
%autosetup

%build
# Pure Python application; byte-compilation is handled automatically by rpmbuild.

%install
install -d %{buildroot}%{python3_sitelib}
cp -a desktop/phonelink %{buildroot}%{python3_sitelib}/phonelink
find %{buildroot}%{python3_sitelib}/phonelink -type d -name '__pycache__' -exec rm -rf {} +

install -d %{buildroot}%{_bindir}
cat > %{buildroot}%{_bindir}/phonelink-desktop <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
exec python3 -m phonelink.app "$@"
EOF
chmod 0755 %{buildroot}%{_bindir}/phonelink-desktop

install -d %{buildroot}%{_datadir}/applications
sed "s|@EXEC_PATH@|%{_bindir}/phonelink-desktop|g" \
    desktop/data/dev.phonelink.Desktop.desktop \
    > %{buildroot}%{_datadir}/applications/dev.phonelink.Desktop.desktop

install -d %{buildroot}%{_datadir}/dbus-1/services
sed "s|@EXEC_PATH@|%{_bindir}/phonelink-desktop|g" \
    desktop/data/dev.phonelink.Desktop.service \
    > %{buildroot}%{_datadir}/dbus-1/services/dev.phonelink.Desktop.service

install -d %{buildroot}%{_datadir}/icons/hicolor/scalable/apps
install -m 0644 desktop/data/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg \
    %{buildroot}%{_datadir}/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/dev.phonelink.Desktop.desktop

%files
%license LICENSE
%doc README.md CHANGELOG.md
%{_bindir}/phonelink-desktop
%{python3_sitelib}/phonelink/
%{_datadir}/applications/dev.phonelink.Desktop.desktop
%{_datadir}/dbus-1/services/dev.phonelink.Desktop.service
%{_datadir}/icons/hicolor/scalable/apps/dev.phonelink.Desktop.svg

%changelog
* Sat Dec 26 2026 Zaida Muzaky <711muzaky@gmail.com> - 1.0.0-1
- Initial v1.0.0 release with unified Synced Link Ocean branding, minimizable
  unified sidebar, notifications, screen mirroring, files, clipboard, photos,
  dual-SIM SMS, and phone calls with PipeWire Bluetooth HFP support.
