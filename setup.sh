#!/usr/bin/env bash
# Run from an extracted complete package or a source tree with local model assets.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
cd "$root"
action=install
offline=0
restart=(--now)
die() { printf '混世魔王：%s\n' "$*" >&2; exit 1; }
for arg in "$@"; do
    case "$arg" in
        --offline) offline=1 ;;
        --no-restart) restart=() ;;
        --check|--uninstall)
            [[ $action == install ]] || die '--check 和 --uninstall 不能同时使用。'
            action=${arg#--} ;;
        -h|--help)
            printf '%s\n' 'bash setup.sh [--offline] [--no-restart] [--check | --uninstall]' \
                '默认补齐依赖并安装到当前用户，重连 IBus 后保留原输入源。' \
                '--offline 禁止联网安装依赖。--check 只检查。--no-restart 在重新登录时生效。'
            exit 0 ;;
        *) die "未知选项 $arg" ;;
    esac
done
((EUID!=0)) || die '请从 GNOME 桌面的终端以普通用户运行，不要对整个脚本使用 sudo。'
[[ -r /etc/os-release ]] || die '未找到系统版本信息。'
. /etc/os-release
[[ ${ID:-} == ubuntu ]] || die '本安装包面向 Ubuntu GNOME 桌面。'
dpkg --compare-versions "$VERSION_ID" ge 22.04 || die '需要 Ubuntu 22.04 或更新的兼容版本。'
arch=$(dpkg --print-architecture)
case "$arch" in
    amd64|arm64) ;;
    *) die "尚不支持该处理器架构 $arch" ;;
esac
if [[ -f SHA256SUMS ]]; then
    sha256sum --check --strict --quiet SHA256SUMS || die '包内文件校验未通过。请使用完整的发行包。'
fi
if [[ $action != check ]]; then
    [[ -n ${DBUS_SESSION_BUS_ADDRESS:-} && ( -n ${DISPLAY:-} || -n ${WAYLAND_DISPLAY:-} ) ]] || \
        die '请在已登录的 Ubuntu GNOME 图形桌面终端执行。仅检查文件可用 --check。'
    case ":${XDG_CURRENT_DESKTOP:-}:" in
        *:GNOME:*) ;;
        *) die '当前会话不是 GNOME，请在 Ubuntu 默认 GNOME 桌面安装。' ;;
    esac
    systemctl --user show -p Version --value >/dev/null || die '无法使用当前用户的 systemd 会话。'
fi
if [[ $action == uninstall ]]; then
    /usr/bin/python3 -IB manage.py uninstall "${restart[@]}"
    echo '混世魔王已从当前用户移除，系统软件包未改动。'
    exit 0
fi
for asset in dictionary.bin lexical.bin core.json lattice.bin characters.json english.txt ngram.bin \
             discourse.nn discourse.json context.nn language.sqlite usage.json; do
    [[ -f $asset && -s $asset ]] || die "缺少或损坏的 2.2.0 文件 $asset。请恢复对应的本地模型文件，详见 MODEL.md。"
done
packages=(ibus gir1.2-ibus-1.0 python3-gi
          gsettings-desktop-schemas libopencc1.1 libopencc-data libstdc++6)
need_build=0
if [[ $arch != amd64 || ! -s hunshi_neural.so || ! -s desktop.bin ]]; then
    need_build=1
    packages+=(g++)
fi
missing=()
for pkg in "${packages[@]}"; do
    if [[ $(dpkg-query -W -f='${db:Status-Status}' "$pkg" 2>/dev/null || true) != installed ]]; then
        missing+=("$pkg")
    fi
done
if (("${#missing[@]}")); then
    printf '缺少依赖：%s\n' "${missing[*]}" >&2
    if ((offline)) || [[ $action == check ]]; then
        die '尚未安装全部依赖，本次检查没有安装系统软件包。'
    fi
    echo '仅在用 APT 安装缺少的依赖时使用 sudo。'
    sudo apt-get update
    sudo apt-get install -y --no-install-recommends --no-remove "${missing[@]}"
fi
if [[ $action == install ]]; then
    systemctl --user is-active --quiet org.freedesktop.IBus.session.GNOME.service || \
        die 'GNOME 的 IBus 服务未运行。请检查输入法框架是否为 IBus，注销后重新登录再执行。'
    [[ $(gsettings writable org.gnome.desktop.input-sources sources) == true ]] || \
        die '当前桌面输入源设置不可写。'
fi
if ((need_build)); then
    echo '编译当前架构的推断库并生成本地查询索引，无需重新训练。'
    work=$(mktemp -d /tmp/devilinput-native.XXXXXXXX)
    trap 'rm -r -- "$work"' EXIT
    mkdir "$work/app"
    cp -R neural ibus scripts core *.py *.nn *.bin *.json english.txt language.sqlite mo.svg COPYING README.md MODEL.md "$work/app/"
    cd "$work/app"
    bash neural/build.sh
fi
[[ -s desktop.bin ]] || die '缺少 2.2.0 的本地查询索引 desktop.bin。'
/usr/bin/python3 -IB scripts/verify_models.py
if [[ $action == check ]]; then
    echo '模型、词库和运行依赖检查通过。没有修改桌面输入源。'
    exit 0
fi
/usr/bin/python3 -IB manage.py install "${restart[@]}"
if (("${#restart[@]}")); then
    echo '安装成功。按 Super（Windows 键）+ 空格切换到「混世魔王」。'
else
    echo '安装成功。注销后重新登录，再用 Super + 空格切换到「混世魔王」。'
fi
