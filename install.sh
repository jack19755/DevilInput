#!/usr/bin/env bash
# DevilInput release bootstrap, also distributed as a separate Release asset.
set -euo pipefail
version='2.1.0'
sha256='c03719ca9d89bf31838eff9806812cb24aecdf546e7d7af69ad195dceda4eedd'
file="DevilInput-${version}-ubuntu.tar.gz"
url="https://github.com/jack19755/DevilInput/releases/download/v${version}/${file}"
archive=
offline=0
args=()
die() { printf '混世魔王：%s\n' "$*" >&2; exit 1; }
while (($#)); do
    case "$1" in
        --archive)
            [[ $# -ge 2 && -n $2 ]] || die '请在 --archive 后面提供本地完整安装包路径。'
            archive=$2
            shift ;;
        --offline) offline=1; args+=("$1") ;;
        --check|--no-restart|--uninstall) args+=("$1") ;;
        --help|-h)
            printf '%s\n' "混世魔王 $version · Ubuntu GNOME / IBus" \
                'bash install.sh [--check] [--offline] [--archive 完整安装包路径] [--no-restart] [--uninstall]' \
                '默认安装并重连 IBus。请用普通桌面用户运行。--check 只验证，不安装依赖。' \
                '离线模式读取本地完整安装包，不下载也不调用 apt-get。'
            exit 0 ;;
        *) die "不认识的参数 $1，使用 --help 查看支持的参数。" ;;
    esac
    shift
done
((EUID!=0)) || die '请用登录 GNOME 的普通用户执行，不要对整个脚本使用 sudo。'
umask 077
tmp=$(mktemp -d /tmp/devilinput.XXXXXXXX)
trap 'rm -r -- "$tmp"' EXIT
trap 'exit 130' INT TERM HUP
if [[ -z $archive && $offline == 1 ]]; then
    dir=$(dirname -- "${BASH_SOURCE[0]:-./install.sh}")
    archive="$dir/$file"
fi
if [[ -n $archive ]]; then
    [[ -f $archive ]] || die "找不到本地安装包 $archive"
    cp -- "$archive" "$tmp/package"
else
    printf '正在从 GitHub Release 下载 %s …\n' "$file"
    if command -v curl >/dev/null; then
        curl -q --fail --location --silent --show-error --retry 3 --connect-timeout 20 \
            --proto '=https' --proto-redir '=https' --output "$tmp/package" "$url"
    elif command -v wget >/dev/null; then
        wget --https-only --timeout=30 --tries=3 -O "$tmp/package" "$url"
    else
        die '下载需要 curl 或 wget。也可以使用 --archive 指定已下载的完整安装包。'
    fi
fi
printf '%s  %s\n' "$sha256" "$tmp/package" | sha256sum --check --status || \
    die '安装包 SHA-256 不匹配，已停止解包。请重新下载对应版本。'
tar --no-same-owner --no-same-permissions -xzf "$tmp/package" -C "$tmp"
bash "$tmp/DevilInput-$version/setup.sh" "${args[@]}"
