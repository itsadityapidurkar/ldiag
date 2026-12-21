# Releasing ldiag

Everything is set up so you can tag `v0.1.0` once and publish across registries.

## 1. Cut a GitHub release tag

```bash
git tag v0.1.0
git push origin v0.1.0
curl -sL https://github.com/itsadityapidurkar/ldiag/archive/refs/tags/v0.1.0.tar.gz | sha256sum
```

Use that exact SHA-256 checksum in the Homebrew, AUR, and Flatpak files below.

## 2. PyPI

```bash
python3 -m pip install --upgrade build twine
python3 -m build
twine upload dist/*
```

Once published, users install with `pipx install ldiag` or `pip install ldiag`.

## 3. npm

```bash
cp -r ldiag packaging/npm/
cd packaging/npm
npm login
npm publish --access public
rm -rf ldiag
```

Once published, users run `npx ldiag` or `npm install -g ldiag` (requires `python3` on the machine).

## 4. Homebrew

1. Replace `REPLACE_WITH_RELEASE_TARBALL_SHA256` in `packaging/homebrew/ldiag.rb`.
2. Push it into your tap repo (`homebrew-ldiag/Formula/ldiag.rb`).
3. Users install with `brew install itsadityapidurkar/ldiag/ldiag`.

## 5. Arch Linux (AUR)

1. Replace `SKIP` in `packaging/aur/PKGBUILD` with the tarball SHA-256.
2. Run `makepkg --printsrcinfo > .SRCINFO` in the AUR git clone.
3. Push `PKGBUILD` and `.SRCINFO` to `ssh://aur@aur.archlinux.org/ldiag.git`.
4. Users install with `yay -S ldiag` or `paru -S ldiag`.

## 6. Fedora (COPR / RPM)

1. Build locally or upload `packaging/fedora/ldiag.spec` to Fedora COPR.
2. Test with `rpmbuild -ba packaging/fedora/ldiag.spec`.
3. Users install with `sudo dnf copr enable itsadityapidurkar/ldiag && sudo dnf install ldiag`.

## 7. Flathub (Flatpak)

1. Replace `REPLACE_WITH_RELEASE_TARBALL_SHA256` in `packaging/flatpak/io.github.itsadityapidurkar.ldiag.yml`.
2. Add AppStream metainfo (`io.github.itsadityapidurkar.ldiag.metainfo.xml`) and a `.desktop` file before submitting a PR to `flathub/flathub`.
3. Note: Flathub enforces sandboxing rules; explain why `ldiag` needs read access to hardware diagnostics or bundle it as a console utility using `flatpak-spawn` where required.
