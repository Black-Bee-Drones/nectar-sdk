#!/usr/bin/env python3
"""Read FCU telemetry and write a CSV. Does not arm, change mode, or send setpoints.

``--env outdoor`` records GPS, compass heading, and relative altitude.
``--env indoor`` records vision pose instead. Local pose and lidar are recorded
in both cases and are not required for a pass.

The process exits 0 when the FCU link came up, motors stayed disarmed, and the
pose source for ``--env`` arrived at least once.

Start the bridge or simulator first. These configs use ``start_driver=False``.

    python3 sensors.py --drone px4 --env outdoor
    python3 sensors.py --drone px4_mavlink --env outdoor --connection udp:0.0.0.0:14540
    python3 sensors.py --drone px4_dds --env outdoor
    python3 sensors.py --drone px4 --env indoor
    python3 sensors.py --drone mavlink --env outdoor --connection udp:127.0.0.1:14551

``--connection`` is the MAVROS ``fcu_url`` for ``mavros`` and ``px4``
(``udp://:14540@127.0.0.1:14580``) and a pymavlink endpoint for ``mavlink`` and
``px4_mavlink`` (``udp:0.0.0.0:14540``). ``px4_dds`` has no connection string;
the MicroXRCEAgent must already be running.
"""

import argparse
import csv
import logging
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import nectar
from nectar.control import (
    DroneFactory,
    MavlinkConfig,
    MavrosConfig,
    PoseSource,
    Px4DdsConfig,
    Px4MavlinkConfig,
    Px4MavrosConfig,
)

log = logging.getLogger("sensors")

COLUMNS = (
    "time_utc",
    "fcu",
    "mode",
    "armed",
    "lat",
    "lon",
    "alt_m",
    "hdg_deg",
    "rel_alt_m",
    "local_x",
    "local_y",
    "local_z",
    "local_yaw_deg",
    "vision_x",
    "vision_y",
    "vision_z",
    "vision_yaw_deg",
    "lidar_m",
)

_DRONES = ("mavros", "mavlink", "px4", "px4_mavlink", "px4_dds")


def build_config(args: argparse.Namespace):
    """Config for a read-only session. Lidar is recorded if it arrives, not waited on."""
    pose_source = PoseSource.VISION if args.env == "indoor" else PoseSource.GPS
    common = {
        "pose_source": pose_source,
        "start_driver": False,
        "expect_lidar": False,
        "sensor_timeout": args.wait,
    }
    if args.drone == "px4_dds":
        return Px4DdsConfig(**common)
    if args.connection:
        common["connection_string"] = args.connection
    if args.drone == "mavros":
        return MavrosConfig(**common)
    if args.drone == "mavlink":
        return MavlinkConfig(**common)
    if args.drone == "px4":
        return Px4MavrosConfig(**common)
    return Px4MavlinkConfig(**common)


def _yaw_deg(yaw_rad: float) -> float:
    return math.degrees(yaw_rad)


def _num(value: Optional[float], digits: int) -> str:
    if value is None:
        return ""
    return f"{value:.{digits}f}"


def read_row(drone, indoor: bool) -> dict:
    """One sample. Missing sensors are empty strings, not zeros."""
    state = drone._transport.state
    local = drone.local_pose
    vision = drone.vision_pose
    lidar = drone._transport.rangefinder
    gps = None if indoor else drone._transport.gps
    heading = None if indoor else drone._transport.heading
    rel_alt = None if indoor else drone._transport.rel_alt

    return {
        "time_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "fcu": "1" if state.connected else "0",
        "mode": state.mode or "",
        "armed": "1" if state.armed else "0",
        "lat": _num(gps.latitude, 7) if gps is not None else "",
        "lon": _num(gps.longitude, 7) if gps is not None else "",
        "alt_m": _num(gps.altitude, 2) if gps is not None else "",
        "hdg_deg": _num(heading, 1) if heading is not None else "",
        "rel_alt_m": _num(rel_alt, 2) if rel_alt is not None else "",
        "local_x": _num(local.position.x, 3) if local is not None else "",
        "local_y": _num(local.position.y, 3) if local is not None else "",
        "local_z": _num(local.position.z, 3) if local is not None else "",
        "local_yaw_deg": _num(_yaw_deg(local.yaw), 1) if local is not None else "",
        "vision_x": _num(vision.position.x, 3) if vision is not None else "",
        "vision_y": _num(vision.position.y, 3) if vision is not None else "",
        "vision_z": _num(vision.position.z, 3) if vision is not None else "",
        "vision_yaw_deg": _num(_yaw_deg(vision.yaw), 1) if vision is not None else "",
        "lidar_m": _num(lidar, 2) if lidar is not None else "",
    }


def live_line(row: dict, indoor: bool) -> str:
    """One terminal line. The pose source for this env is the field to watch."""
    pose = (
        f"vision={row['vision_x']},{row['vision_y']},{row['vision_z']}"
        if indoor
        else f"gps={row['lat']},{row['lon']},{row['alt_m']} hdg={row['hdg_deg']}"
    )
    local = f"local={row['local_x']},{row['local_y']},{row['local_z']}"
    return (
        f"{row['time_utc'][11:23]} fcu={row['fcu']} mode={row['mode'] or '-'} "
        f"armed={row['armed']} {pose} {local} lidar={row['lidar_m'] or '-'}"
    )


class Tally:
    def __init__(self) -> None:
        self.n = 0
        self.fcu = 0
        self.armed = 0
        self.gps = 0
        self.local = 0
        self.vision = 0
        self.lidar = 0
        self.modes: set[str] = set()

    def add(self, row: dict) -> None:
        self.n += 1
        if row["fcu"] == "1":
            self.fcu += 1
        if row["armed"] == "1":
            self.armed += 1
        if row["lat"]:
            self.gps += 1
        if row["local_x"]:
            self.local += 1
        if row["vision_x"]:
            self.vision += 1
        if row["lidar_m"]:
            self.lidar += 1
        if row["mode"]:
            self.modes.add(row["mode"])

    def ok(self, indoor: bool) -> bool:
        source = self.vision if indoor else self.gps
        return self.n > 0 and self.fcu > 0 and self.armed == 0 and source > 0

    def report(self, indoor: bool) -> str:
        source = "vision" if indoor else "gps"
        source_n = self.vision if indoor else self.gps
        modes = ",".join(sorted(self.modes)) if self.modes else "-"
        verdict = "pass" if self.ok(indoor) else "fail"
        return (
            f"{verdict}: samples={self.n} fcu={self.fcu}/{self.n} "
            f"armed_samples={self.armed} {source}={source_n}/{self.n} "
            f"local={self.local}/{self.n} lidar={self.lidar}/{self.n} modes={modes}"
        )


def default_log_path(drone: str, env: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return Path(f"bench_{stamp}_{drone}_{env}.csv")


def run(drone, args: argparse.Namespace, log_path: Path) -> int:
    indoor = args.env == "indoor"
    period = 1.0 / args.hz
    tally = Tally()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        fh.flush()
        log.info("Writing %s", log_path.resolve())
        start = time.monotonic()
        while time.monotonic() - start < args.duration:
            row = read_row(drone, indoor)
            writer.writerow(row)
            fh.flush()
            tally.add(row)
            log.info("%s", live_line(row, indoor))
            remaining = args.duration - (time.monotonic() - start)
            drone.delay(min(period, max(0.0, remaining)))
    summary = tally.report(indoor)
    log.info("%s", summary)
    return 0 if tally.ok(indoor) else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--drone", choices=_DRONES, default="mavros")
    parser.add_argument("--env", choices=("outdoor", "indoor"), default="outdoor")
    parser.add_argument(
        "--connection",
        default=None,
        help="MAVROS fcu_url or pymavlink endpoint. Not used with px4_dds.",
    )
    parser.add_argument(
        "--duration", type=float, default=30.0, help="Seconds to sample. Default: 30"
    )
    parser.add_argument("--hz", type=float, default=1.0, help="Sample rate. Default: 1")
    parser.add_argument(
        "--wait",
        type=float,
        default=10.0,
        help="Seconds to wait for the pose source before the first sample. Default: 10",
    )
    parser.add_argument(
        "--log",
        default=None,
        help="CSV path. Default: bench_<utc>_<drone>_<env>.csv in the current directory.",
    )
    args = parser.parse_args()
    if args.hz <= 0:
        parser.error("--hz must be > 0")
    if args.duration <= 0:
        parser.error("--duration must be > 0")
    if args.drone == "px4_dds" and args.connection:
        parser.error("--connection is not used with --drone px4_dds")
    return args


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    args = parse_args()
    log_path = Path(args.log) if args.log else default_log_path(args.drone, args.env)
    nectar.init()
    drone = DroneFactory.create(args.drone, build_config(args))
    try:
        code = run(drone, args, log_path)
    except KeyboardInterrupt:
        log.info("Interrupted")
        code = 1
    finally:
        drone.cleanup()
        nectar.shutdown()
    raise SystemExit(code)


if __name__ == "__main__":
    main()
