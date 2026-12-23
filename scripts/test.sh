#!/bin/sh
# Runs the independent test groups at the same time. Needs internet.
cd "$(dirname "$0")/../tests" || exit 1
logs=$(mktemp -d)
trap 'rm -rf "$logs"' EXIT
groups="Instances.test_lifecycle Instances.test_failed_download_changes_nothing
Instances.test_missing_folder_is_an_error_not_an_empty_list Instances.test_paths_cannot_escape
Instances.test_versions Instances.test_default_mods_can_be_left_out
Instances.test_upgrade_without_controller_support Mods PluginUpdate Filter Pin Server"
pids=""
for g in $groups; do
  python3 -m unittest -v "test_backend.$g" >"$logs/$g" 2>&1 &
  pids="$pids $!"
done
failed=0
for p in $pids; do wait "$p" || failed=1; done
cat "$logs"/*
exit $failed
