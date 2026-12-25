#!/bin/sh
# Runs the independent test groups at the same time. Needs internet.
cd "$(dirname "$0")/../tests" || exit 1
logs=$(mktemp -d)
trap 'rm -rf "$logs"' EXIT
groups="test_backend.Instances.test_lifecycle test_backend.Instances.test_failed_download_changes_nothing
test_backend.Instances.test_missing_folder_is_an_error_not_an_empty_list
test_backend.Instances.test_paths_cannot_escape test_backend.Instances.test_versions
test_backend.Instances.test_default_mods_can_be_left_out
test_backend.Instances.test_upgrade_without_controller_support test_backend.Mods test_backend.PluginUpdate
test_backend.Filter test_backend.Pin test_backend.Server test_worlds.Worlds test_worlds.Moving
test_worlds.Packs"
pids=""
for g in $groups; do
  python3 -m unittest -v "$g" >"$logs/$g" 2>&1 &
  pids="$pids $!"
done
failed=0
for p in $pids; do wait "$p" || failed=1; done
cat "$logs"/*
exit $failed
