# Replayboys studio color configuration

Choose one file for the whole project, including render workers. Keep the
`luts/` directory beside the file. Both profiles use ACEScg for scene-linear
work and start with **Rec.1886 Rec.709 - Display → Showgrade**.

| File | Use | ACES 2.0 output |
| --- | --- | --- |
| [config.ocio](config.ocio) | OCIO 2.1 through 2.3, or mixed-version projects | Three 97³ LUTs sampled from OCIO 2.4.2 |
| [config-2.4.ocio](config-2.4.ocio) | OCIO 2.4.2 or newer, including Nuke 17.1v3 | Native OCIO built-ins |

In Nuke, open Project Settings, select OCIO and choose the custom config
path. Set the project path to the selected file. Use the same path on other
machines that open the script. Keep the selection local to the project until
you compare representative frames. [Foundry lists OCIO 2.4.2 for Nuke 17.1v3](https://learn.foundry.com/nuke/17.1v3/content/resources/index.html).
[OCIO 2.4.2 finalized the ACES 2 implementation](https://github.com/AcademySoftwareFoundation/OpenColorIO/releases/tag/v2.4.2).

## Reopening work

Both profiles preserve the original color space names, aliases, role mappings,
file rules, display and view names, looks, and named transforms. The same
selection can now produce different pixels. Check the following before
switching a project.

| Selection | Change in both profiles |
| --- | --- |
| V-Log V-Gamut | Uses the Panasonic V-Log curve. The previous curve used RED Log3G10 coefficients. |
| Linear REDWideGamutRGB | Uses the RED matrix that matches the Log3G10 input. |
| Sony Venice | Uses the Venice matrices for S-Gamut3 and S-Gamut3.Cine, for linear and S-Log3 inputs. |
| Camera Rec.709 | Applies the camera transfer curve and the correct matrix direction. |
| AppleLog | Uses the OCIO Apple Log matrix. The 2.1 profile uses the existing sampled curve for values from 0 to 1. |
| Display P3 - Display | Uses the piecewise sRGB curve with P3-D65 primaries. The original used gamma 2.4. |
| ACES 1.0 HDR views | Retain their menu names and now use the ACES 1.1 1000-nit HDR transforms. The original used SDR. |
| ACES 2.0 views | Replace the rev060 candidate transforms. The full HDR view targets Rec.2020. P3Limited and Filmic HDR target P3-D65. |
| Video (colorimetric) | Apps that filter views by encoding now offer this view for sRGB and sRGB - Texture. The showgrade and ReplayboysFilmicBase outputs retain Raw to avoid reversing the look. |

Use **P3Limited** for a P3 HDR monitor. A full Rec.2020 signal may contain
colors outside P3. Keep the existing Showgrade defaults for projects that
use those LUTs. The SDR and HDR Showgrade slots expect ARRI LogC3 EI800 as
input. For custom LUTs, use the [project copy procedure](#custom-showgrade-luts).

For an exact historical setup, copy `config.ocio.bak` to a separate project
folder as `config.ocio` with the matching original `luts/` tree. Use the
original show-specific LUTs where applicable. The archive is byte-identical
to `config.ocio` at revision `74c4ca4`. Its rev060 LUTs remain in the tree.

## Direct Rec.709 views

On **Rec.1886 Rec.709 - Display**, Showgrade, ARRI ALF2 and ARRI Reveal
send their encoded output directly to the display. The older profile also
uses this path for ACES 2.0 SDR. Native ACES 2.0, Filmic, P3 and HDR keep
their existing paths. The original shared views still handle other displays.

The stock tables have nonnegative values. Tetrahedral interpolation on the
existing grid preserves that lower bound. On the tested default and lossless
CPU paths, the old round trip through XYZ left a redundant clamp at zero.
Removing it keeps the original LUT and interpolation. The inverse retains
the original display conversion. The extra `Direct -` spaces are internal.
Leave `OCIO_INACTIVE_COLORSPACES` unset or include those spaces in the override.

On an M2 Ultra with OCIO 2.4.2, the affected ACEScg transforms took about
13% less CPU time than at `5e78938`. LogC3 EI800 to Showgrade took about
22% less. These are medians of 12 warmed calls on 524,288 float RGBA pixels.
Every timed output matched byte for byte. Timings depend on the CPU and OCIO
version. They cover only the transform. Check GPU viewers separately.
With optimizations disabled, the old XYZ conversion introduces rounding
differences. Use the project copy below to retain that conversion.

## Custom Showgrade LUTs

**Keep the stock LUTs with the direct profiles.** A custom SDR LUT can
return negative values. OCIO cannot automatically restore the original
clamp when a file is replaced. Run this command with PyOpenColorIO 2.4.2
or newer to create a new project folder outside this checkout.

```sh
python3 tools/rec709.py /path/to/project/ocio
```

The command copies both profiles and the LUTs. It restores the original
shared views in the copies and refuses to overwrite an existing folder.
Replace only the project copy of `luts/showgrade/showgrade_sdr.cube` or
`showgrade_hdr.cube` with the appropriate Rec.709 or Rec.2100 PQ output.
Use that project's config on every workstation and render worker.

## Sampling limits

The older profile uses ACEScct to sample the native output over the ACEScg
range from zero to 1024 for SDR and zero to 4096 for HDR. Filmic applies the
same ACEScc look before the output transform in both profiles. Tetrahedral
interpolation approximates the native output. Use the native profile for
critical color review when all applications support it. Avoid changing
profiles midway through a sequence.

On OCIO 2.4.2, the maximum absolute channel difference was 0.00121 or less
on the nine standard test colors. A separate stress test used 5,000 RGB
triples with independently sampled channels from 2⁻⁷ to 2⁵. The table shows
absolute differences in encoded RGB, taking the largest channel per pixel.
The largest errors occurred near gamut boundaries. These values do not
predict a particular shot's appearance.

| Output and display | Median | 95th percentile | Maximum |
| --- | ---: | ---: | ---: |
| SDR on Rec.709 | 0.000188 | 0.004348 | 0.112264 |
| HDR Rec.2020 on Rec.2100 PQ | 0.000088 | 0.009447 | 0.248208 |
| HDR P3Limited on Rec.2100 PQ | 0.000083 | 0.002063 | 0.025702 |
| HDR P3Limited on ST2084 P3-D65 | 0.000115 | 0.014672 | 0.203270 |
| HDR Rec.2020 on ST2084 P3-D65 | 0.000109 | 0.006286 | 0.595704 |

## Maintain and verify

Edit `config-2.4.ocio` as the source. Regenerate `config.ocio` and the
three ACES 2.0 tables together in a development checkout. The build uses
PyOpenColorIO 2.4.2. Neither profile needs Python at runtime.

```sh
python3 tools/build_compat.py
python3 tools/check_compat.py
python3 tools/benchmark_views.py config.ocio
python3 tools/benchmark_views.py config-2.4.ocio
ociocheck --iconfig config.ocio
ociocheck --iconfig config-2.4.ocio
```

The benchmark compares direct outputs with the shared views in memory.
Use `--reference /path/to/previous/config.ocio` to compare against an older
copy of the same profile. Use `--lossless` to time lossless optimization.
The verification checks all LUT vertices, compares direct output bits in
both CPU modes and checks the inverse processors.

The Python checks compare both profiles with the archive on OCIO 2.4.2
and later. They compare corrected inputs with the OCIO Studio config and
the ACES outputs with the built-ins. On OCIO 2.2 or 2.3 the checker tests
the older profile only. Run the first `ociocheck` command with OCIO 2.1 to
verify the minimum reader. These are CPU checks. They do not qualify a
GPU viewer, a calibrated display or an artist render.

## License and credits

The original author provides this configuration as-is for development only.

- Original configuration by Finn Jaeger at Replayboys
- OCIO 2.0 assistance from Doug Walker at Autodesk
- ARRI transforms by ARRI
- ACES transforms by AMPAS
- Additional contributions by the OCIO community
- Original Apple Log LUT and matrix by Shebanjah Klaasen
