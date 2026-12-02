#!/usr/bin/env bash
# Replays #899: two checkouts running scripts/check-periphery.sh at the same
# time. Periphery used to build every checkout into one shared folder,
# ~/Library/Caches/com.github.peripheryapp/DerivedData-<hash of the project
# name>, so all but one scan stopped with "database is locked", and a scan could
# read another branch's index.
#
# Copies the real script into two fake checkouts and runs both at once with a
# fake `xcodebuild` and `periphery` first on PATH. The fake xcodebuild holds a
# lock on its DerivedData folder (as xcodebuild's build.db does) until both
# builds have started, and writes which checkout built the index. The fake
# periphery behaves like 2.21.2: without --index-store-path it builds into the
# shared cache folder itself. Both scans must pass, each reading its own index.
#
# Needs only bash and python3, so it runs on Linux too.
set -euo pipefail

repo="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

mkdir -p "$work/bin" "$work/signals" "$work/home"
cat >"$work/bin/xcodebuild" <<'FAKE'
#!/usr/bin/env bash
derived=""
while (($#)); do
  if [[ "$1" == "-derivedDataPath" ]]; then derived="$2"; fi
  shift
done
[[ -n "$derived" ]] || { echo "fake xcodebuild: no -derivedDataPath" >&2; exit 64; }
mkdir -p "$derived"
if ! mkdir "$derived/build.db.lock" 2>/dev/null; then
  echo "error: unable to attach DB: error: accessing build database \"$derived/build.db\": database is locked" >&2
  echo "** BUILD FAILED **" >&2
  exit 65
fi
touch "$FAKE_SIGNALS/$(basename "$PWD").started"
# Hold the database until the other checkout's build has started too. The
# deadline only stops a hang when the other build already failed.
for _ in $(seq 1 400); do
  [[ -e "$FAKE_SIGNALS/a.started" && -e "$FAKE_SIGNALS/b.started" ]] && break
  sleep 0.05
done
mkdir -p "$derived/Index.noindex/DataStore"
echo "$PWD" >"$derived/Index.noindex/DataStore/built-from"
rmdir "$derived/build.db.lock"
[[ -e "$FAKE_SIGNALS/a.started" && -e "$FAKE_SIGNALS/b.started" ]]
FAKE
cat >"$work/bin/periphery" <<'FAKE'
#!/usr/bin/env bash
store=""
args=("$@")
while (($#)); do
  if [[ "$1" == "--index-store-path" ]]; then store="$2"; fi
  shift
done
if [[ -z "$store" ]]; then
  shared="$HOME/Library/Caches/com.github.peripheryapp/DerivedData-9a9d8bf3-c9ed9d2e-c9ed9d2e"
  xcodebuild -project Spotiglass.xcodeproj -derivedDataPath "$shared" build >&2 || exit 1
  store="$shared/Index.noindex/DataStore"
fi
built_from="$(cat "$store/built-from")"
if [[ "$built_from" != "$PWD" ]]; then
  echo "fake periphery: $PWD read the index built from $built_from" >&2
  exit 1
fi
echo "${args[*]}" >"$PWD/periphery-args"
echo "[]"
FAKE
chmod +x "$work/bin/xcodebuild" "$work/bin/periphery"

for name in a b; do
  mkdir -p "$work/$name/scripts"
  cp "$repo/scripts/check-periphery.sh" "$work/$name/scripts/"
  echo "[]" >"$work/$name/scripts/periphery-baseline.json"
done

run() {
  (cd "$work/$1" && env -i PATH="$work/bin:$PATH" HOME="$work/home" \
    FAKE_SIGNALS="$work/signals" ./scripts/check-periphery.sh) \
    >"$work/$1.log" 2>&1
}

run a &
pid_a=$!
run b &
pid_b=$!
fail=0
wait "$pid_a" || fail=1
wait "$pid_b" || fail=1

for name in a b; do
  if ! grep -q "0 new findings" "$work/$name.log"; then
    echo "FAIL: the scan in checkout $name did not finish:" >&2
    sed 's/^/    /' "$work/$name.log" >&2
    fail=1
  elif ! grep -q -- "--index-store-path build/DerivedData-periphery/Index.noindex/DataStore" \
    "$work/$name/periphery-args"; then
    echo "FAIL: checkout $name did not scan its own build folder: $(cat "$work/$name/periphery-args")" >&2
    fail=1
  fi
done
if [[ -e "$work/home/Library/Caches/com.github.peripheryapp" ]]; then
  echo "FAIL: a scan built into periphery's shared cache folder" >&2
  fail=1
fi

if ((fail)); then
  exit 1
fi
echo "check-periphery.sh: two checkouts scan at once, each its own build: ok"
