#!/usr/bin/env python3
"""Build the OCIO 2.1 distribution from config-2.4.ocio, including the ACES 2 LUTs."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import PyOpenColorIO as ocio


ROOT = Path(__file__).resolve().parents[1]
AP0 = "ACES2065-1"
XYZ = "CIE-XYZ-D65"
SDR = "Rec.1886 Rec.709 - Display"
PQ = "Rec.2100-PQ - Display"
SIZE = 97
# ACES 2 clamps AP1 to [0, 1024] for SDR and [0, 4096] for HDR.
# Use that whole interval and place black exactly at the first grid point.
BLACK = 0.0729055341958355
# Bake only the output transform. Filmic uses the studio look before this step.
OUTPUTS = {
    "ACES 2.0 SDR": (SDR, "SDR-100nit-Rec709"),
    "ACES 2.0 HDR 1000nit": (PQ, "HDR-1000nit-Rec2020"),
    "ACES 2.0 HDR P3Limited 1000nit": ("ST2084-P3-D65 - Display", "HDR-1000nit-P3D65"),
}
FILMIC = {
    "ACES 2.0 Filmic": "ACES 2.0 SDR",
    "ACES 2.0 Filmic HDR 1000nit": "ACES 2.0 HDR P3Limited 1000nit",
}


def shaper(display):
    stops = 10 if display == SDR else 12
    return [
        ocio.ColorSpaceTransform(AP0, "ACEScct"),
        ocio.RangeTransform(minInValue=BLACK, maxInValue=(stops + 9.72) / 17.52,
                            minOutValue=0, maxOutValue=1),
    ]


def bake(config, folder):
    for display, _ in OUTPUTS.values():
        config.addColorSpace(ocio.ColorSpace(
            name="Bake " + display, fromReference=ocio.GroupTransform(shaper(display))
        ))
    baker = ocio.Baker()
    baker.setConfig(config)
    baker.setFormat("resolve_cube")
    baker.setCubeSize(SIZE)
    for view, (display, stem) in OUTPUTS.items():
        baker.setInputSpace("Bake " + display)
        baker.setDisplayView(display, view)
        baker.bake(str(folder / (stem + ".cube")))


def adapt_views(config):
    for name in [*OUTPUTS, *FILMIC]:
        display, stem = OUTPUTS[FILMIC.get(name, name)]
        view = config.getViewTransform(name)
        steps = shaper(display)
        if name in FILMIC:
            steps.insert(0, ocio.LookTransform(AP0, AP0, "Replayboys Filmic LMT"))
        steps.extend([
            ocio.FileTransform(src=f"ACES2/{stem}.cube", interpolation=ocio.INTERP_TETRAHEDRAL),
            ocio.ColorSpaceTransform(display, XYZ),
        ])
        view.setTransform(ocio.GroupTransform(steps), ocio.VIEWTRANSFORM_DIR_FROM_REFERENCE)
        view.setDescription(f"{view.getDescription()} Sampled from OCIO 2.4.2 on a {SIZE}³ grid.")
        config.addViewTransform(view)


def adapt_spaces(config):
    # OCIO 2.1 has no built-ins for these transforms. Use the same matrices and
    # analytic curves where possible. The existing Apple Log LUT covers 0 to 1.
    for name, direction in [
        ("Display P3 - Display", ocio.COLORSPACE_DIR_FROM_REFERENCE),
        ("ARRI LogC4", ocio.COLORSPACE_DIR_TO_REFERENCE),
        ("AppleLog", ocio.COLORSPACE_DIR_TO_REFERENCE),
    ]:
        space = config.getColorSpace(name)
        group = config.getProcessor(space.getTransform(direction)).createGroupTransform()
        if name == "AppleLog":
            curve, matrix = group
            if not isinstance(curve, ocio.Lut1DTransform) or not isinstance(matrix, ocio.MatrixTransform):
                raise ValueError("Unexpected Apple Log transform")
            group = ocio.GroupTransform([
                ocio.FileTransform(src="apple/AppleLogToLin-v1.0.spi1d", interpolation=ocio.INTERP_LINEAR),
                matrix,
            ])
        space.setTransform(group, direction)
        config.addColorSpace(space)


def main():
    if ocio.GetVersion() != "2.4.2":
        raise SystemExit("Use PyOpenColorIO 2.4.2 for reproducible ACES 2.0 tables.")
    for key in ("OCIO_ACTIVE_DISPLAYS", "OCIO_ACTIVE_VIEWS", "OCIO_INACTIVE_COLORSPACES"):
        os.environ.pop(key, None)
    source = str(ROOT / "config-2.4.ocio")
    config = ocio.Config.CreateFromFile(source)
    config.validate()
    adapt_spaces(config)
    adapt_views(config)
    config.setVersion(2, 1)
    config.setName("Replayboys Studio - OCIO 2.1")
    config.setDescription(
        "Studio ACEScg workflow with ACES 2.0 LUTs for OCIO 2.1.\n"
        "Showgrade expects LogC3 EI800 to Rec.709 (SDR) or Rec.2100 PQ (HDR)."
    )
    config.validate()
    with TemporaryDirectory(dir=ROOT) as temp:
        folder = Path(temp)
        tables = folder / "luts" / "ACES2"
        tables.mkdir(parents=True)
        bake(ocio.Config.CreateFromFile(source), tables)
        # Omit only defaults emitted by the OCIO serializer.
        lines = (line.rstrip() for line in config.serialize().splitlines()
                 if line.strip() not in ('equalitygroup: ""', 'allocation: uniform', 'family: ""'))
        output = folder / "config.ocio"
        output.write_text("\n".join(lines) + "\n", encoding="utf-8")
        check = ocio.Config.CreateFromFile(str(output))
        check.addSearchPath(str(ROOT / "luts"))
        check.validate()
        for view in [*OUTPUTS, *FILMIC]:
            display, _ = OUTPUTS[FILMIC.get(view, view)]
            check.getProcessor("ACEScg", display, view, ocio.TRANSFORM_DIR_FORWARD)
        for _, stem in OUTPUTS.values():
            table = tables / (stem + ".cube")
            table.replace(ROOT / "luts" / "ACES2" / table.name)
        output.replace(ROOT / "config.ocio")


if __name__ == "__main__":
    main()
