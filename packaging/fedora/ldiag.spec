Name:           ldiag
Version:        0.1.0
Release:        1%{?dist}
Summary:        Checks what's slowing down, heating up, or filling up your Linux machine

License:        MIT
URL:            https://github.com/itsadityapidurkar/ldiag
Source0:        %{url}/archive/refs/tags/v%{version}/%{name}-%{version}.tar.gz

BuildArch:      noarch
BuildRequires:  python3-devel
BuildRequires:  python3-setuptools
BuildRequires:  python3-pip
BuildRequires:  python3-wheel
Requires:       python3 >= 3.10
Recommends:     smartmontools
Recommends:     power-profiles-daemon
Recommends:     libnotify

%description
ldiag is a command-line and full-screen terminal tool for checking thermals,
fan speeds, disk and LUKS latency, RAM/zram usage, CPU/GPU status, failed
systemd units, network posture, and lightweight benchmarks. Uses only the
Python 3 standard library.

%prep
%autosetup

%build
%pyproject_wheel

%install
%pyproject_install
%pyproject_save_files ldiag

%check
python3 -m unittest discover -s tests -v

%files -f %{pyproject_files}
%license LICENSE
%doc README.md
%{_bindir}/ldiag

%changelog
* Tue Dec 22 2026 Aditya Pidurkar - 0.1.0-1
- Initial release
