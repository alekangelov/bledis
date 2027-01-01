#!/bin/sh
# Builds tools/resp_tool.blood and runs it with the given arguments; with none, only builds.
# A build entry has to live under the package's source root, so the parser's sources and the
# tool are copied into a package of their own under build/.
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
work="$root/build/resp_tool"
. "$root/tools/env.sh"
mkdir -p "$work/src/resp"
sed 's/entry: "bledis.main"/entry: "bledis.resp_tool.main"/' "$root/package.blood" > "$work/package.blood"
rm -f "$work/src/resp/"*.blood
for f in "$root"/src/resp/*.blood; do
    case $f in
        *_tests.blood) ;;
        *) cp "$f" "$work/src/resp/" ;;
    esac
done
cp "$root/tools/resp_tool.blood" "$work/src/main.blood"
(cd "$work" && blood build -o bin src/main.blood >build.log 2>&1) || { cat "$work/build.log" >&2; exit 1; }
[ $# -eq 0 ] && exit 0
exec "$work/bin" "$@"
