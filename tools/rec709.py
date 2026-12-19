"""Manage the direct Rec.709 outputs and create project copies for custom LUTs."""

import argparse
import os
from pathlib import Path
import shutil

import PyOpenColorIO as ocio


ROOT = Path(__file__).resolve().parents[1]
SDR = "Rec.1886 Rec.709 - Display"
XYZ = "CIE-XYZ-D65"
PREFIX = "Direct - "
COMMON = ("Showgrade", "ARRI ALF2", "ARRI Reveal")
LEGACY = ("ACES 2.0 SDR",)


def direct_views(config):
    return COMMON + (LEGACY if config.getMinorVersion() == 1 else ())


def add_direct_view(config, view):
    """Reuse the existing encoded output and preserve the original inverse."""
    steps = list(config.getViewTransform(view).getTransform(ocio.VIEWTRANSFORM_DIR_FROM_REFERENCE))
    decode = steps[-1]
    if (not isinstance(decode, ocio.ColorSpaceTransform) or decode.getSrc() != SDR
            or decode.getDst() != XYZ or decode.getDirection() != ocio.TRANSFORM_DIR_FORWARD):
        raise ValueError(f"{view} does not end in a Rec.709 to XYZ conversion")
    # Keep a separate destination even for Showgrade. Using the source space
    # itself would skip the input range check when reading an encoded look.
    name = PREFIX + view
    if config.getColorSpace(name) is not None:
        raise ValueError(f"Destination already exists: {name}")
    config.addColorSpace(ocio.ColorSpace(
        name=name, family="Output", encoding="sdr-video", bitDepth=ocio.BIT_DEPTH_F32,
        fromReference=steps[0] if len(steps) == 2 else ocio.GroupTransform(steps[:-1]),
        toReference=ocio.GroupTransform(steps + [ocio.ColorSpaceTransform(XYZ, SDR)],
                                        direction=ocio.TRANSFORM_DIR_INVERSE),
    ))
    config.setInactiveColorSpaces(config.getInactiveColorSpaces() + ", " + name)
    rule = config.getDisplayViewRule(SDR, view)
    config.removeDisplayView(SDR, view)
    config.addDisplayView(SDR, view, "", name, "", rule, "")


def restore_shared_views(config):
    """Restore the shared display conversion, including the clamp for negative LUT outputs."""
    direct = direct_views(config)
    inactive = [s.strip() for s in config.getInactiveColorSpaces().split(",")]
    for view in direct:
        name = PREFIX + view
        if config.getDisplayViewColorSpaceName(SDR, view) != name:
            raise ValueError(f"Unexpected destination for {view}")
        config.removeDisplayView(SDR, view)
        config.addDisplaySharedView(SDR, view)
        config.removeColorSpace(name)
        inactive.remove(name)
    config.setInactiveColorSpaces(", ".join(inactive))
    config.validate()


def serialize(config):
    # Omit only defaults emitted by the OCIO serializer.
    lines = (line.rstrip() for line in config.serialize().splitlines()
             if line.strip() not in ('equalitygroup: ""', 'allocation: uniform', 'family: ""'))
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new project directory for both profiles and LUTs")
    args = parser.parse_args()
    destination = args.destination.resolve()
    if destination.exists() or ROOT in destination.parents:
        parser.error("Choose a new directory outside the studio config folder")
    for key in ("OCIO_ACTIVE_DISPLAYS", "OCIO_ACTIVE_VIEWS", "OCIO_INACTIVE_COLORSPACES"):
        os.environ.pop(key, None)
    profiles = {}
    for filename in ("config.ocio", "config-2.4.ocio"):
        config = ocio.Config.CreateFromFile(str(ROOT / filename))
        restore_shared_views(config)
        profiles[filename] = serialize(config)
    destination.mkdir()
    shutil.copytree(ROOT / "luts", destination / "luts")
    for filename, contents in profiles.items():
        path = destination / filename
        path.write_text(contents, encoding="utf-8")
        check = ocio.Config.CreateFromFile(str(path))
        check.validate()
        check.getProcessor("ACEScg", SDR, "Showgrade", ocio.TRANSFORM_DIR_FORWARD)
    print(f"Project configs and LUTs ready in {destination}")


if __name__ == "__main__":
    main()
