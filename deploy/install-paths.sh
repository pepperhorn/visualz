#!/bin/bash
# Source from install.sh before changing the target machine.
check_install_paths() {
    local destination=$1 source_dir=$2 path
    path=$destination
    while [[ $path != / ]]; do
        if [[ -L $path ]]; then
            echo "visualz install: refusing symlink ancestor: $path" >&2
            return 1
        fi
        path=$(dirname -- "$path")
    done
    for path in "$destination" "$destination/visualz" "$destination/web" "$destination/tools"; do
        if [[ -L $path || ( -e $path && ! -d $path ) ]]; then
            echo "visualz install: refusing non-directory or symlink destination: $path" >&2
            return 1
        fi
    done
    local source_real destination_real
    source_real=$(realpath -m -- "$source_dir")
    destination_real=$(realpath -m -- "$destination")
    if [[ $source_real == "$destination_real" || $source_real == "$destination_real/"* ]]; then
        echo 'visualz install: run from a separate source checkout' >&2
        return 1
    fi
}
