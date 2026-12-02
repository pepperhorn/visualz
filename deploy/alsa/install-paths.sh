#!/bin/bash
# Sourced by the recorder installer; validate every copied path before mutation.
check_recorder_paths() {
    local source_dir=$1 destination=$2 path ancestor source_real destination_real
    source_real=$(realpath -- "$source_dir")
    destination_real=$(realpath -- "$destination")
    if [[ $source_real == "$destination_real" || $source_real == "$destination_real/"* || $destination_real == "$source_real/"* ]]; then
        echo 'refusing overlapping source checkout and installation' >&2
        return 1
    fi
    for path in "$source_dir/visualz/recorder" "$source_dir/web/recorder"; do
        [[ -d $path && ! -L $path ]] || { echo "incomplete recorder checkout: $path" >&2; return 1; }
        [[ -z $(find "$path" ! -type d ! -type f -print -quit) ]] || { echo "refusing symlink or special file in $path" >&2; return 1; }
        ancestor=$path
        while [[ $ancestor != / ]]; do
            [[ ! -L $ancestor ]] || { echo "refusing symlink ancestor: $ancestor" >&2; return 1; }
            ancestor=$(dirname -- "$ancestor")
        done
    done
    for path in visualz/recorder/{__main__,__init__,api,capture,drives,recover,service,sim,writer}.py web/recorder/{index.html,recorder.css,recorder.js}; do
        [[ -f $source_dir/$path && -s $source_dir/$path && -r $source_dir/$path ]] || { echo "incomplete recorder checkout: $path" >&2; return 1; }
    done
    for path in "$destination/visualz" "$destination/web"; do
        [[ -d $path ]] || { echo "existing Visualz install required: $path" >&2; return 1; }
        ancestor=$path
        while [[ $ancestor != / ]]; do
            [[ ! -L $ancestor ]] || { echo "refusing symlink ancestor: $ancestor" >&2; return 1; }
            ancestor=$(dirname -- "$ancestor")
        done
    done
    for path in "$destination/visualz/recorder" "$destination/web/recorder"; do
        [[ ! -e $path && ! -L $path ]] || { echo "refusing to replace $path; follow rollback guide first" >&2; return 1; }
    done
}

check_recorder_cli() {
    local source_dir=$1 usage
    shift
    if ! usage=$(cd -- "$source_dir" && "$@" /usr/bin/python3 -E -B -m visualz.recorder --help); then
        echo 'cannot run the recorder checkout; install its dependencies before continuing' >&2
        return 1
    fi
    if ! grep -Eq '^[[:space:]]+--expected-uuid([[:space:]]|$)' <<<"$usage"; then
        echo 'recorder checkout does not support required --expected-uuid' >&2
        return 1
    fi
}

install_recorder_trees() {
    local source_dir=$1 destination=$2 tree
    for tree in visualz web; do
        cp -R -- "$source_dir/$tree/recorder" "$destination/$tree/recorder"
        chown -R root:root "$destination/$tree/recorder"
        chmod -R u=rwX,go=rX "$destination/$tree/recorder"
    done
}
