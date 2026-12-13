"""RealSense + Isaac ROS Visual SLAM.

``distro`` selects the YAML and the RealSense node name. ``color:=true`` and
``viz:=true`` override that file for one launch. ``params_file`` replaces it.
"""

import os

from launch_ros.actions import ComposableNodeContainer, Node
from launch_ros.descriptions import ComposableNode

import launch
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration


def _config_dir() -> str:
    """Resolve the config dir from the source tree, else the installed share."""
    here = os.path.dirname(os.path.abspath(__file__))
    src = os.path.join(os.path.dirname(here), "nectar", "control", "localization", "config")
    if os.path.isdir(src):
        return src
    from ament_index_python.packages import get_package_share_directory

    return os.path.join(get_package_share_directory("nectar"), "control", "localization", "config")


def _setup(context, *_args, **_kwargs):
    chosen = LaunchConfiguration("distro").perform(context)
    if chosen == "jazzy":
        default_params = os.path.join(_config_dir(), "vslam_realsense_jazzy.yaml")
        camera_namespace = ""
    else:
        default_params = os.path.join(_config_dir(), "vslam_realsense.yaml")
        camera_namespace = "camera"

    requested = LaunchConfiguration("params_file").perform(context).strip()
    params = requested or default_params
    camera_parameters = [params]
    if LaunchConfiguration("color").perform(context) == "true":
        camera_parameters.append(
            {
                "enable_color": True,
                "rgb_camera.color_profile": "640x480x30",
            }
        )
    slam_parameters = [params]
    if LaunchConfiguration("viz").perform(context) == "true":
        slam_parameters.append(
            {
                "enable_slam_visualization": True,
                "enable_landmarks_view": True,
                "enable_observations_view": True,
            }
        )

    return [
        ComposableNodeContainer(
            name="visual_slam_launch_container",
            namespace="",
            package="rclcpp_components",
            executable="component_container",
            composable_node_descriptions=[
                ComposableNode(
                    name="visual_slam_node",
                    package="isaac_ros_visual_slam",
                    plugin="nvidia::isaac_ros::visual_slam::VisualSlamNode",
                    parameters=slam_parameters,
                    remappings=[
                        ("visual_slam/image_0", "camera/infra1/image_rect_raw"),
                        ("visual_slam/camera_info_0", "camera/infra1/camera_info"),
                        ("visual_slam/image_1", "camera/infra2/image_rect_raw"),
                        ("visual_slam/camera_info_1", "camera/infra2/camera_info"),
                        ("visual_slam/imu", "camera/imu"),
                    ],
                ),
            ],
            output="screen",
        ),
        Node(
            name="camera",
            namespace=camera_namespace,
            package="realsense2_camera",
            executable="realsense2_camera_node",
            output="screen",
            parameters=camera_parameters,
        ),
    ]


def generate_launch_description():
    return launch.LaunchDescription(
        [
            DeclareLaunchArgument(
                "distro",
                default_value="humble",
                choices=["humble", "jazzy"],
                description="humble: Isaac ROS 3.2 node /camera/camera. "
                "jazzy: Isaac ROS 4.6 node /camera.",
            ),
            DeclareLaunchArgument(
                "color",
                default_value="false",
                choices=["true", "false"],
                description="Turn the color stream on at 640x480x30. false leaves the YAML value.",
            ),
            DeclareLaunchArgument(
                "viz",
                default_value="false",
                choices=["true", "false"],
                description="Publish /visual_slam/vis/* (landmarks, observations, map).",
            ),
            DeclareLaunchArgument(
                "params_file",
                default_value="",
                description="YAML override. Empty uses the distro default.",
            ),
            OpaqueFunction(function=_setup),
        ]
    )
