"""Compare warmed OCIO CPU display transforms on deterministic float RGBA pixels."""

import argparse
from array import array
from math import isfinite
import os
from random import Random
from statistics import median
from time import perf_counter_ns

import PyOpenColorIO as ocio

from rec709 import SDR, direct_views, restore_shared_views


SCENE = "ACEScg"
LOGC = "ARRI LogC3 (EI800)"
SHOWGRADE = "Showgrade"
ROUNDS = 12


def sample_pixels(count):
    rng = Random(42)
    pixels = array("f")
    for index in range(count):
        exposure = 2 ** rng.uniform(-12, 8)
        if index % 16 == 0:
            rgb = (0.0, 0.0, 0.0)
        elif index % 4 == 0:
            rgb = (exposure,) * 3
        else:
            power = 6 if index % 2 else 1
            rgb = tuple(exposure * rng.random() ** power for _ in range(3))
        pixels.extend((*rgb, (index % 17) / 16))
    return pixels


def verify_outputs(outputs, source_alpha, label):
    reference, candidate = outputs
    if reference.tobytes() != candidate.tobytes():
        raise RuntimeError(f"{label}: reference and candidate RGBA bytes differ")
    if not all(map(isfinite, reference)):
        raise RuntimeError(f"{label}: output contains a nonfinite value")
    if source_alpha is not None and reference[3::4].tobytes() != source_alpha:
        raise RuntimeError(f"{label}: output alpha differs from input alpha")


def benchmark(processors, pixels, view, label, route_index):
    transforms = [processor.applyRGBA for processor in processors]
    source_alpha = pixels[3::4].tobytes() if view == SHOWGRADE else None
    outputs = [pixels[:], pixels[:]]
    for transform, buffer in zip(transforms, outputs):
        if transform(buffer) is not None:
            raise RuntimeError("applyRGBA requires the in-place float buffer overload")
    verify_outputs(outputs, source_alpha, f"{label} warm-up")

    elapsed = [[], []]
    for round_index in range(ROUNDS):
        first = (route_index + round_index) % 2
        for index in (first, 1 - first):
            buffer = pixels[:]
            transform = transforms[index]
            start = perf_counter_ns()
            transform(buffer)
            duration = perf_counter_ns() - start
            elapsed[index].append(duration)
            outputs[index] = buffer
        verify_outputs(outputs, source_alpha, f"{label} round {round_index + 1}")
    return [median(times) / 1e6 for times in elapsed]


def compare(args):
    if os.getenv("OCIO_OPTIMIZATION_FLAGS"):
        raise RuntimeError("Unset OCIO_OPTIMIZATION_FLAGS to select optimization with --lossless")
    configs = [ocio.Config.CreateFromFile(path) for path in (args.reference or args.candidate, args.candidate)]
    if not args.reference:
        restore_shared_views(configs[0])
    versions = [f"{config.getMajorVersion()}.{config.getMinorVersion()}" for config in configs]
    if versions[0] != versions[1]:
        raise RuntimeError(f"Profile versions differ: reference {versions[0]}, candidate {versions[1]}")
    for config in configs:
        config.validate()

    mode = ocio.OPTIMIZATION_LOSSLESS if args.lossless else ocio.OPTIMIZATION_DEFAULT
    scene_pixels = sample_pixels(args.pixels)
    routes = [(SCENE, view, scene_pixels) for view in (args.view or direct_views(configs[1]))]
    if not args.view:
        log_pixels = scene_pixels[:]
        to_log = configs[0].getProcessor(SCENE, LOGC).getOptimizedCPUProcessor(mode)
        if to_log.applyRGBA(log_pixels) is not None or not all(map(isfinite, log_pixels)):
            raise RuntimeError(f"Could not prepare finite in-place RGBA input for {LOGC}")
        routes.append((LOGC, SHOWGRADE, log_pixels))

    print(f"OCIO {ocio.GetVersion()} | profile {versions[0]} | "
          f"{'lossless' if args.lossless else 'default'} | {args.pixels:,} pixels | {ROUNDS} timed rounds")
    print(f"{SDR} | reference {args.reference or 'shared views'} -> candidate {args.candidate}")
    for index, (source, view, pixels) in enumerate(routes):
        processors = [
            config.getProcessor(source, SDR, view, ocio.TRANSFORM_DIR_FORWARD)
            .getOptimizedCPUProcessor(mode)
            for config in configs
        ]
        label = f"{source} / {view}"
        before, after = benchmark(processors, pixels, view, label, index)
        change = (after / before - 1) * 100
        print(f"{label} | median {before:.3f} -> {after:.3f} ms | "
              f"{change:+.2f}% CPU time | RGBA bit-identical")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", help="path to the candidate OCIO profile")
    parser.add_argument("--reference", help="previous profile (defaults to the same config with shared views)")
    parser.add_argument("--view", action="append", help="benchmark this ACEScg view instead of the default views (repeatable)")
    parser.add_argument("--pixels", type=int, default=1_048_576)
    parser.add_argument("--lossless", action="store_true", help="use OCIO lossless optimizations for both profiles")
    args = parser.parse_args()
    if args.pixels < 1:
        parser.error("--pixels must be positive")
    try:
        compare(args)
    except (ocio.Exception, RuntimeError, ValueError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()
