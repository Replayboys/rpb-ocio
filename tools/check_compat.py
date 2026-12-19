"""Check both studio profiles against the archive and OCIO's reference transforms."""

from array import array
from itertools import product
import math
import os
from pathlib import Path
import random
from tempfile import TemporaryDirectory

import PyOpenColorIO as ocio

from rec709 import PREFIX, direct_views, restore_shared_views, serialize


ROOT = Path(__file__).resolve().parents[1]
AP0 = "ACES2065-1"
XYZ = "CIE-XYZ-D65"
P3 = "Display P3 - Display"
SDR = "Rec.1886 Rec.709 - Display"
PQ = "Rec.2100-PQ - Display"
FORWARD = ocio.TRANSFORM_DIR_FORWARD
INVERSE = ocio.TRANSFORM_DIR_INVERSE
STUDIO = "studio-config-v2.2.0_aces-v1.3_ocio-v2.4"
# Independent AP0 results for [0.8, 0.2, 0.1] from the OCIO Studio config above.
# Also run these probes on libraries that predate built-in configs.
CHANGED = {
    "V-Log V-Gamut": (4.95735741, 0.15982553, -0.06768536),
    "Linear REDWideGamutRGB": (0.65792704, 0.22501145, 0.01690869),
    "Linear Venice S-Gamut3": (0.66423863, 0.21417800, 0.08807161),
    "Linear Venice S-Gamut3.Cine": (0.59403718, 0.20407636, 0.07145981),
    "S-Log3 Venice S-Gamut3": (5.02565622, 0.11773613, -0.11814329),
    "S-Log3 Venice S-Gamut3.Cine": (4.27403259, -0.03860919, -0.24115868),
    "Camera Rec.709": (0.30654624, 0.1047082, 0.03694035),
    "AppleLog": (1.60498619, 0.11516505, -0.01124507),
    P3: (0.3247771, 0.07280415, 0.01085179),
}
OUTPUT = {
    "ACES 1.0 HDR 1000nit": "HDR-VIDEO-1000nit-15nit-REC2020lim_1.1",
    "ACES 1.0 HDR P3Limited 1000nit": "HDR-VIDEO-1000nit-15nit-P3lim_1.1",
    "ACES 2.0 SDR": "SDR-100nit-REC709_2.0",
    "ACES 2.0 Filmic": "SDR-100nit-REC709_2.0",
    "ACES 2.0 HDR 1000nit": "HDR-1000nit-REC2020_2.0",
    "ACES 2.0 HDR P3Limited 1000nit": "HDR-1000nit-P3-D65_2.0",
    "ACES 2.0 Filmic HDR 1000nit": "HDR-1000nit-P3-D65_2.0",
}
ENCODED = ((0, 0, 0), (.18, .18, .18), (.5, .5, .5), (1, 1, 1),
           (.9, .05, .05), (.05, .9, .05), (.05, .05, .9))
PROBES = ENCODED + ((4, 2, .5), (16, 4, 1))
IMAGE_EXTENSIONS = ("jpg", "jpeg", "tga", "png", "tif", "tiff", "exr")
FILE_PATHS = (
    "plates/untagged.mov",
    "plates/untagged",
    "plates/shot_AcEsCg.dpx",
    "plates/shot_AcEsCg.png",
    "plates/shot_AcEsCg.PNG",
    "textures/albedo_srgb_tx.exr",
    "textures/albedo_srgb_texture.exr",
    "textures/albedo_SRGB_TX.exr",
    "textures/albedo_SRGB_TEXTURE.exr",
    "textures/albedo_lin_rec709.jpg",
    "textures/albedo_lin_srgb.jpg",
    "textures/albedo_LIN_REC709.jpg",
    "textures/albedo_LIN_SRGB.jpg",
    "textures/albedo_srgb_tx_lin_srgb.exr",
    "assets/material_lin_srgb.usdz[albedo.PNG]",
    "assets/material.usdz[albedo_AcEsCg.EXR]",
    "assets/material.usdz[albedo.png].bak",
    "assets/material.zip[albedo.png]",
    *(
        path
        for ext in IMAGE_EXTENSIONS
        for path in (f"texture.{ext}", f"texture.{ext.upper()}",
                     f"asset.usdz[texture.{ext}]", f"asset.UsDz[texture.{ext.upper()}]")
    ),
)


def equal(label, expected, actual):
    if expected != actual:
        raise ValueError(f"{label}: expected {expected!r}, got {actual!r}")


def file_rule_result(config, rules, path):
    name, index = config.getColorSpaceFromFilepath(path)
    return rules.getName(index), name, config.getColorSpace(name).getName()


def check_file_rules(original, candidate):
    original_rules, candidate_rules = original.getFileRules(), candidate.getFileRules()
    for path in FILE_PATHS:
        equal(f"file rule for {path!r} (rule, result, color space)",
              file_rule_result(original, original_rules, path),
              file_rule_result(candidate, candidate_rules, path))


def cpu(config, *args):
    return config.getProcessor(*args).getDefaultCPUProcessor()


def matches(label, expected, actual, tol=1e-6):
    if not all(math.isclose(a, b, rel_tol=tol, abs_tol=tol)
               for a, b in zip(expected, actual)):
        raise ValueError(f"{label}: expected {expected}, got {actual}")


def compare(label, before, after, probes=PROBES, tol=1e-6):
    for rgb in probes:
        matches(f"{label} at {rgb}", before.applyRGB(rgb), after.applyRGB(rgb), tol)


def check_spaces(old, new, studio):
    args = (ocio.SEARCH_REFERENCE_SPACE_ALL, ocio.COLORSPACE_ALL)
    names = list(old.getColorSpaceNames(*args))
    internal = [PREFIX + view for view in direct_views(new)]
    equal("color spaces", names + internal, list(new.getColorSpaceNames(*args)))
    equal("active spaces", list(old.getColorSpaceNames()), list(new.getColorSpaceNames()))
    for name in names:
        a, b = old.getColorSpace(name), new.getColorSpace(name)
        for alias in a.getAliases():
            equal(alias, name, new.getColorSpace(alias).getName())
        equal(name, a.isData(), b.isData())
        equal(name, a.getReferenceSpaceType(), b.getReferenceSpaceType())
        if a.getEncoding():
            equal(name, a.getEncoding(), b.getEncoding())
        if not b.getEncoding() or not list(b.getCategories()):
            raise ValueError(f"Missing encoding or category on {name}")
        src, ref = name, old
        if name in CHANGED:
            matches(name, CHANGED[name], cpu(new, name, AP0).applyRGB([.8, .2, .1]), 1e-5)
            if studio is None:
                continue
            src, ref = ("Apple Log" if name == "AppleLog" else name), studio
        # The 2.1 Apple Log input LUT covers encoded values 0..1 only.
        tol = 1e-5 if name == "AppleLog" else 1e-6
        compare(name, cpu(ref, src, AP0), cpu(new, name, AP0), ENCODED, tol)
        if name != "AppleLog":
            compare(name, cpu(ref, AP0, src), cpu(new, AP0, name))
        else:
            for rgb in ENCODED:
                scene = cpu(new, name, AP0).applyRGB(rgb)
                matches(name, rgb, cpu(new, AP0, name).applyRGB(scene), 5e-4)
    for name in old.getNamedTransformNames(ocio.NAMEDTRANSFORM_ALL):
        for alias in old.getNamedTransform(name).getAliases():
            equal(alias, name, new.getNamedTransform(alias).getName())
        for direction in (FORWARD, INVERSE):
            compare(name, cpu(old, name, direction), cpu(new, name, direction))
    for name in old.getLookNames():
        transform = ocio.LookTransform(AP0, AP0, name)
        for direction in (FORWARD, INVERSE):
            compare(name, cpu(old, transform, direction), cpu(new, transform, direction))
    return len(names)


def output_reference(config, view, display):
    ops = [ocio.ColorSpaceTransform("ACEScg", AP0)]
    if "Filmic" in view:
        ops.append(ocio.LookTransform(AP0, AP0, "Replayboys Filmic LMT"))
    ops.extend([
        ocio.BuiltinTransform("ACES-OUTPUT - ACES2065-1_to_CIE-XYZ-D65 - " + OUTPUT[view]),
        ocio.ColorSpaceTransform(XYZ, display),
    ])
    return cpu(config, ocio.GroupTransform(ops))


def check_displays(old, new, modern):
    equal("default display", SDR, new.getDefaultDisplay())
    equal("default view", "Showgrade", new.getDefaultView(SDR))
    equal("default transform", old.getDefaultViewTransformName(), new.getDefaultViewTransformName())
    equal("displays", list(old.getDisplays()), list(new.getDisplays()))
    for space in ("showgrade", "ReplayboysFilmicBase"):
        for display in old.getDisplays():
            equal(space, ["Raw"], list(new.getViews(display, space)))
            compare(space, cpu(old, space, display, "Raw", FORWARD),
                    cpu(new, space, display, "Raw", FORWARD))
    for space in ("sRGB", "sRGB - Texture"):
        equal(space, ["Video (colorimetric)", "Raw"], list(new.getViews(SDR, space)))
    equal("shared views", list(old.getSharedViews()), list(new.getSharedViews()))
    for kind in (ocio.VIEW_SHARED, ocio.VIEW_DISPLAY_DEFINED):
        equal("virtual display", list(old.getVirtualDisplayViews(kind)),
              list(new.getVirtualDisplayViews(kind)))
    # Keep the original display pipeline but use the independently checked P3 curve.
    # OCIO 2.2.1 loses default_view_transform when copying a Config.
    corrected = load("config.ocio.bak")
    corrected.addColorSpace(new.getColorSpace(P3))
    count = 0
    for display in old.getDisplays():
        for source in ((), ("ACEScg",), ("ACEScct",), (SDR,), (PQ,), ("Raw",)):
            equal(f"{display} {source}", list(old.getViews(display, *source)),
                  list(new.getViews(display, *source)))
        for view in old.getViews(display):
            count += 1
            label = f"{display} / {view}"
            args = ("ACEScg", display, view, FORWARD)
            actual = cpu(new, *args)
            new.getProcessor("ACEScg", display, view, INVERSE)
            if view.startswith("ACES 2.0") and not modern:
                # The older runtime has no independent ACES 2 implementation.
                for rgb in PROBES:
                    if not all(map(math.isfinite, actual.applyRGB(rgb))):
                        raise ValueError(f"Nonfinite {label} at {rgb}")
            elif view in OUTPUT:
                baked = view.startswith("ACES 2.0") and new.getMinorVersion() == 1
                compare(label, output_reference(new, view, display), actual,
                        tol=.002 if baked else 1e-6)
            else:
                compare(label, cpu(corrected, *args), actual)
    return count


# The direct view is valid only when the same LUT has no negative vertices.
# Check the actual processor, so a custom file or a changed interpolation fails.
TABLES = {
    "Showgrade": ("showgrade/showgrade_sdr.cube", 33),
    "ARRI ALF2": ("ARRI/alf2/ARRI_LogC2Video_709_33.cube", 33),
    "ARRI Reveal": ("ARRI/reveal/ARRI_LogC4-to-Gamma24_Rec709-D65_v1-65.cube", 65),
    "ACES 2.0 SDR": ("ACES2/SDR-100nit-Rec709.cube", 97),
}


def check_direct_table(reference, config, view):
    filename, size = TABLES[view]
    # The processor cache may share identical ARRI and Showgrade tables.
    # Inspect the resolved path with sharing disabled so each stays independent.
    config.setProcessorCacheFlags(ocio.PROCESSOR_CACHE_OFF)
    try:
        proc = config.getProcessor("ACEScg", SDR, view, FORWARD)
        paths = list(proc.getProcessorMetadata().getFiles())
        equal(view + " LUT", [ROOT / "luts" / filename], [Path(p).resolve() for p in paths])
    finally:
        config.setProcessorCacheFlags(ocio.PROCESSOR_CACHE_DEFAULT)
    shared = reference.getProcessor("ACEScg", SDR, view, FORWARD)
    for mode in (ocio.OPTIMIZATION_DEFAULT, ocio.OPTIMIZATION_LOSSLESS):
        original = list(shared.getOptimizedProcessor(mode).createGroupTransform())
        direct = list(proc.getOptimizedProcessor(mode).createGroupTransform())
        clamp = original[-1]
        if (not isinstance(clamp, ocio.RangeTransform) or clamp.getMinInValue() != 0
                or clamp.getMinOutValue() != 0 or clamp.hasMaxInValue() or clamp.hasMaxOutValue()):
            raise ValueError(f"{view} no longer ends in a lower clamp at zero")
        equal(view + " before clamp", config.getProcessor(ocio.GroupTransform(original[:-1])).getCacheID(),
              config.getProcessor(ocio.GroupTransform(direct)).getCacheID())
    lut = direct[-1]
    if not isinstance(lut, ocio.Lut3DTransform) or lut.getInterpolation() != ocio.INTERP_TETRAHEDRAL:
        raise ValueError(f"{view} needs a tetrahedral 3D LUT")
    equal(view + " grid size", size, lut.getGridSize())
    for r, g, b in product(range(size), repeat=3):
        if not all(math.isfinite(x) and x >= 0 for x in lut.getValue(r, g, b)):
            raise ValueError(f"{view} needs the shared path for LUT vertex {(r, g, b)}")


def check_custom_showgrade(reference):
    # Reload exactly what the project helper writes. A negative red value
    # distinguishes the original shared view from an unclamped direct output.
    with TemporaryDirectory() as temp:
        path = Path(temp) / "config.ocio"
        path.write_text(serialize(reference), encoding="utf-8")
        lut = path.parent / "luts" / TABLES["Showgrade"][0]
        lut.parent.mkdir(parents=True)
        lut.write_text("LUT_3D_SIZE 2\n" + "-0.25 0.25 0.5\n" * 8, encoding="ascii")
        project = ocio.Config.CreateFromFile(str(path))
        project.validate()
        proc = project.getProcessor("ARRI LogC3 (EI800)", SDR, "Showgrade", FORWARD)
        for mode in (ocio.OPTIMIZATION_DEFAULT, ocio.OPTIMIZATION_LOSSLESS):
            result = proc.getOptimizedCPUProcessor(mode).applyRGBA([0.5, 0.5, 0.5, 0.75])
            equal("custom Showgrade clamp", [0.0, 0.25, 0.5, 0.75], list(result))


def check_direct_views(reference, config):
    spaces = list(reference.getColorSpaceNames(ocio.SEARCH_REFERENCE_SPACE_ALL, ocio.COLORSPACE_ALL))
    values = array("f")
    for rgb in product((-0.125, -0.0, 0.0, 0.01059099, 0.18, 0.5, 1.0, 1.25), repeat=3):
        values.extend((*rgb, 0.5))
    rand = random.Random(2026)
    for _ in range(512):
        values.extend((rand.uniform(-0.2, 1.2), rand.uniform(-0.2, 1.2), rand.uniform(-0.2, 1.2), rand.random()))
    highlights = array("f")
    for rgb in product((-16, -0.001, 0, 0.18, 1, 16, 1024, 4096, 65504), repeat=3):
        highlights.extend((*rgb, 0.25))

    equal("direct views", list(direct_views(config)), list(config.getViews(ocio.VIEW_DISPLAY_DEFINED, SDR)))
    for src in spaces:
        equal(src + " views", list(reference.getViews(SDR, src)), list(config.getViews(SDR, src)))
    for view in direct_views(config):
        check_direct_table(reference, config, view)
        for src in spaces:
            label = f"{src} / {view}"
            inverse = [c.getProcessor(src, SDR, view, INVERSE).getCacheID() for c in (reference, config)]
            equal(label + " inverse", *inverse)
            forward = [c.getProcessor(src, SDR, view, FORWARD) for c in (reference, config)]
            samples = values + highlights if src in ("ACEScg", AP0) else values
            for mode in (ocio.OPTIMIZATION_DEFAULT, ocio.OPTIMIZATION_LOSSLESS):
                buffers = [samples[:], samples[:]]
                for proc, pixels in zip(forward, buffers):
                    equal(label + " buffer", None, proc.getOptimizedCPUProcessor(mode).applyRGBA(pixels))
                if not all(map(math.isfinite, buffers[0])) or buffers[0].tobytes() != buffers[1].tobytes():
                    raise ValueError(f"Nonfinite or changed RGBA for {label} at {mode}")
                if src == "ACEScg" and buffers[1][3::4].tobytes() != samples[3::4].tobytes():
                    raise ValueError(f"Changed alpha for {label}")


def stress(compat, native):
    # Report the tails separately. A finite cube cannot exactly reproduce the
    # native transform near gamut boundaries. Use the same pixels on every view.
    rand = random.Random(42)
    pixels = [[2 ** rand.uniform(-7, 5) for _ in range(3)] for _ in range(5000)]
    for display in (SDR, PQ, "ST2084-P3-D65 - Display"):
        for view in compat.getViews(display):
            if not view.startswith("ACES 2.0") or (display != SDR and "HDR" not in view):
                continue
            a, b = (cpu(c, "ACEScg", display, view, FORWARD) for c in (compat, native))
            errors = sorted(max(abs(x - y) for x, y in zip(a.applyRGB(rgb), b.applyRGB(rgb)))
                            for rgb in pixels)
            if not all(map(math.isfinite, errors)):
                raise ValueError(f"Nonfinite stress result for {display} / {view}")
            print(f"{display} / {view}: median {errors[2500]:.6f}, "
                  f"p95 {errors[4749]:.6f}, max {errors[-1]:.6f}")


def load(name):
    config = ocio.Config.CreateFromFile(str(ROOT / name))
    config.validate()
    return config


def main():
    for key in ("OCIO_ACTIVE_DISPLAYS", "OCIO_ACTIVE_VIEWS", "OCIO_INACTIVE_COLORSPACES"):
        os.environ.pop(key, None)
    if os.getenv("OCIO_OPTIMIZATION_FLAGS"):
        raise ValueError("Unset OCIO_OPTIMIZATION_FLAGS before testing")
    old = load("config.ocio.bak")
    profiles = {1: load("config.ocio")}
    modern = tuple(map(int, ocio.GetVersion().split(".")[:3])) >= (2, 4, 2)
    studio = None
    if modern:
        profiles[4] = load("config-2.4.ocio")
        studio = ocio.Config.CreateFromBuiltinConfig(STUDIO)
    for minor, config in profiles.items():
        equal("profile", (2, minor), (config.getMajorVersion(), config.getMinorVersion()))
        equal("roles", dict(old.getRoles(), reference=AP0), dict(config.getRoles()))
        check_file_rules(old, config)
        spaces = check_spaces(old, config, studio)
        views = check_displays(old, config, modern)
        reference = load("config.ocio" if minor == 1 else "config-2.4.ocio")
        restore_shared_views(reference)
        check_custom_showgrade(reference)
        check_direct_views(reference, config)
        print(f"OCIO {ocio.GetVersion()} passed profile 2.{minor}: {spaces} spaces, "
              f"{views} display/view pairs, {len(FILE_PATHS)} file paths.")
    if modern:
        stress(profiles[1], profiles[4])


if __name__ == "__main__":
    main()
