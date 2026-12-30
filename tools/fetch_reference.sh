#!/bin/sh
# Get the organisers' engines, client package and rules, and check that they are the version we tested
# with. They are third-party material without a licence, so they are not stored in our repository.
#
# They came from https://github.com/anantjain29/iit-pokerbots-2026. On 29 December 2026 that page was no
# longer public. If the download fails, unpack organisers-files.zip in the project folder and run this again.
set -e
cd "$(dirname "$0")/.."
dir=reference/iit-pokerbots-2026
if [ ! -e "$dir/prelims/engine.py" ]; then
    if ! GIT_TERMINAL_PROMPT=0 git clone -q https://github.com/anantjain29/iit-pokerbots-2026 "$dir"; then
        echo "Could not download the organisers' files. Unpack organisers-files.zip here, then run this again."
        exit 1
    fi
    git -C "$dir" checkout -q c2f3d3c6c23c6a5fb16858a88bbdc32ead5316a9
fi
if command -v sha256sum > /dev/null; then check="sha256sum"; else check="shasum -a 256"; fi
if ! $check -c tools/reference.sha256 > /dev/null; then
    echo "These are not the files we tested with. Compare the ones named above before you trust any result."
    exit 1
fi
echo "reference ready at $dir"
