pkgname=game-booster
pkgver=1.4.0
pkgrel=1
install=game-booster.install
pkgdesc="Lightweight GameTools & Auto .exe Session Switcher for CachyOS Linux (Niri Wayland)"
arch=('any')
license=('MIT')
depends=(
    'python'
    'python-gobject'
    'gtk4'
    'libadwaita'
    'python-cairo'
    'libnotify'
    'power-profiles-daemon'
    'gamemode'
    'util-linux'
)
source=(
    'daemon.py'
    'gt_i18n.py'
    'ui.py'
    'helper.py'
    'game-booster-ctl'
    'game-booster-setup-boost'
    'game-booster.service'
    'game-booster.desktop'
    'game-booster.svg'
)
sha256sums=('SKIP' 'SKIP' 'SKIP' 'SKIP' 'SKIP' 'SKIP' 'SKIP' 'SKIP' 'SKIP')

package() {
    install -Dm755 "${srcdir}/daemon.py" "${pkgdir}/usr/lib/game-booster/daemon.py"
    install -Dm644 "${srcdir}/gt_i18n.py" "${pkgdir}/usr/lib/game-booster/gt_i18n.py"
    install -Dm755 "${srcdir}/ui.py" "${pkgdir}/usr/lib/game-booster/ui.py"
    install -Dm755 "${srcdir}/helper.py" "${pkgdir}/usr/lib/game-booster/helper.py"
    install -Dm755 "${srcdir}/game-booster-ctl" "${pkgdir}/usr/bin/game-booster-ctl"
    install -Dm755 "${srcdir}/game-booster-setup-boost" "${pkgdir}/usr/bin/game-booster-setup-boost"
    ln -sf /usr/lib/game-booster/ui.py "${pkgdir}/usr/bin/game-booster"
    install -Dm644 "${srcdir}/game-booster.service" "${pkgdir}/usr/lib/systemd/user/game-booster.service"
    install -Dm644 "${srcdir}/game-booster.desktop" "${pkgdir}/usr/share/applications/game-booster.desktop"
    install -Dm644 "${srcdir}/game-booster.svg" "${pkgdir}/usr/share/icons/hicolor/scalable/apps/game-booster.svg"
}
