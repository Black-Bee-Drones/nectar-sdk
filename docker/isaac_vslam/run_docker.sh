#!/bin/bash
# RealSense + Isaac ROS Visual SLAM.
#   ISAAC=3.2 (default)  Humble / JetPack 6, isaac_ros_common/run_dev.sh
#   ISAAC=4.6            Jazzy / JetPack 7.2, isaac-ros CLI
#   BUILD=1              with 4.6, build the image if it is not local
# Inside the container: nectar-vslam
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SDK_DIR="$(dirname "$(dirname "$SCRIPT_DIR")")"
ISAAC="${ISAAC:-3.2}"
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-14}"

run_humble() {
    # shellcheck disable=SC1091
    source "$SDK_DIR/scripts/lib/config.sh" >/dev/null 2>&1 || true
    local version="${ISAAC_ROS_VERSION:-release-3.2}"
    local workspace common run_dev
    workspace="$(dirname "$(dirname "$SDK_DIR")")"
    common="$workspace/src/isaac_ros_common"
    run_dev="$common/scripts/run_dev.sh"

    if [[ ! -d "$common" ]]; then
        echo "Cloning isaac_ros_common ($version) into $common"
        git clone -b "$version" \
            https://github.com/NVIDIA-ISAAC-ROS/isaac_ros_common.git "$common"
    fi

    # Dockerfile.nectar is found via CONFIG_DOCKER_SEARCH_DIRS.
    # /dev/bus/usb stays visible across USB re-enumeration. Do not mount all of /dev.
    cat >"$common/scripts/.isaac_ros_common-config" <<EOF
CONFIG_IMAGE_KEY=ros2_humble.realsense.nectar
CONFIG_DOCKER_SEARCH_DIRS=($SCRIPT_DIR)
CONFIG_CONTAINER_NAME_SUFFIX=nectar
EOF

    echo "Isaac ROS $version (ROS_DOMAIN_ID=$ROS_DOMAIN_ID)"
    exec "$run_dev" -d "$workspace" -a "-v /dev/bus/usb:/dev/bus/usb" "$@"
}

run_jazzy() {
    if ! command -v isaac-ros >/dev/null 2>&1; then
        echo "isaac-ros is not installed." >&2
        echo "sudo apt-get install isaac-ros-cli && sudo isaac-ros init docker" >&2
        exit 1
    fi

    export ISAAC_ROS_WS="${ISAAC_ROS_WS:-$HOME/workspaces/isaac_ros-dev}"
    if [[ ! -d "$ISAAC_ROS_WS" ]]; then
        echo "ISAAC_ROS_WS does not exist: $ISAAC_ROS_WS" >&2
        echo "Run isaac-ros activate once, or set ISAAC_ROS_WS." >&2
        exit 1
    fi

    local args_file start_args
    args_file="$(mktemp)"
    trap 'rm -f "$args_file"' RETURN
    # The workspace bind is applied after DOCKER_ARGS_FILE, so a mount under
    # /workspaces/isaac_ros-dev would be hidden. /opt/nectar-sdk is outside it.
    cat >"$args_file" <<EOF
-v ${SDK_DIR}:/opt/nectar-sdk
-v ${SCRIPT_DIR}/nectar-vslam:/usr/local/bin/nectar-vslam:ro
-e NECTAR_SDK_DIR=/opt/nectar-sdk
EOF
    export DOCKER_ARGS_FILE="$args_file"

    echo "Isaac ROS 4.6 (ROS_DOMAIN_ID=$ROS_DOMAIN_ID)"
    echo "Inside the container: nectar-vslam"
    start_args=(--start-only)
    if [[ "${BUILD:-}" == "1" ]]; then
        start_args=()
    fi
    exec isaac-ros activate \
        -c "docker.image.additional_image_keys=[realsense, vslam]" \
        "${start_args[@]}"
}

case "$ISAAC" in
    3.2 | release-3.2) run_humble "$@" ;;
    4.6 | release-4.6) run_jazzy "$@" ;;
    *)
        echo "ISAAC must be 3.2 or 4.6 (got: $ISAAC)" >&2
        exit 1
        ;;
esac
