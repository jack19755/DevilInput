#!/usr/bin/env bash
# DevilInput release bootstrap, also distributed as a separate Release asset.
set -euo pipefail
version='2.2.0'
sha256='a8cbbdb48f94455687ab4deb830b3c5fe12d433ceb51263d1fd11d676a3011ef'
preview_sha256='290afe4aeef74a4f253c7100be7640cc3f003d95e8da069f2643dedc23e3c76a'
preview=0
preview_args=()
archive=
offline=0
args=()
die() { printf '混世魔王：%s\n' "$*" >&2; exit 1; }
while (($#)); do
    case "$1" in
        --archive)
            [[ $# -ge 2 && -n $2 ]] || die '请在 --archive 后面提供本地归档路径。'
            archive=$2
            shift ;;
        --offline) offline=1; args+=("$1") ;;
        --check) args+=("$1"); preview_args+=("$1") ;;
        --preview) preview=1 ;;
        --text) preview=1; preview_args+=("$1") ;;
        --no-restart|--uninstall) args+=("$1") ;;
        --help|-h)
            printf '%s\n' "混世魔王 $version · Ubuntu GNOME / IBus" \
                'bash install.sh [--check] [--offline] [--archive 本地归档路径] [--no-restart] [--uninstall]' \
                'bash install.sh --preview [--offline] [--check | --text]' \
                '--preview 仅试打，不安装或修改输入源。--text 直接使用终端试打。' \
                '默认安装并重连 IBus。请用普通桌面用户运行。--check 只验证，不安装依赖。' \
                '离线模式读取对应的本地安装包或试打包，不下载也不调用 apt-get。'
            exit 0 ;;
        *) die "不认识的参数 $1，使用 --help 查看支持的参数。" ;;
    esac
    shift
done
((EUID!=0)) || die '请用登录 GNOME 的普通用户执行，不要对整个脚本使用 sudo。'
top="DevilInput-$version"
file="$top-ubuntu.tar.gz"
if ((preview)); then
    for arg in "${args[@]}"; do
        [[ $arg != --uninstall && $arg != --no-restart ]] || die '试打模式不能执行安装或卸载操作。'
    done
    ((${#preview_args[@]} <= 1)) || die '试打的 --check 和 --text 只能选择一个。'
    [[ $(uname -m) == x86_64 ]] || die 'Ubuntu 免安装试打包仅支持 amd64。'
    top="$top-ubuntu-portable"
    file="$top.tar.gz"
    sha256=$preview_sha256
fi
url="https://github.com/jack19755/DevilInput/releases/download/v${version}/${file}"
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
if ((preview)); then
    (cd "$tmp/$top" && sha256sum --check --strict --quiet SHA256SUMS)
    bash "$tmp/$top/try.sh" "${preview_args[@]}"
else
    bash "$tmp/$top/setup.sh" "${args[@]}"
fi
