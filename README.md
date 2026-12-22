# OptiSync

OptiSync is a portable LED target for checking whether high-speed cameras
exposed corresponding frames at the same time. Cameras record the light
pattern. An audio recorder can capture the same clock through a digital
input. This gives an independent check even when every camera saved the
expected number of frames.

**Rev B is an unbuilt engineering prototype.** The [KiCad 10 project](board/OptiSync.kicad_pro),
[schematic PDF](prototype/schematic.pdf), [assembly data](board/manufacturing),
[review Gerbers and drills](prototype/OptiSync-B-review.zip), [firmware](firmware)
and [analysis software](python/optisync) are available. No order has been
placed. Keep the charge link open. The board needs an assembly orientation
review and bench qualification before field use.

**[Rev B order files for JLCPCB](order/Rev-B/)** include the
[Gerbers and drills](order/Rev-B/OptiSync-B-Gerbers.zip),
[BOM](order/Rev-B/BOM.csv) and [placement file](order/Rev-B/CPL.csv)
for all 189 top-side parts. Use all three files from the same commit.

![Rev B component placement viewed from the camera](prototype/board.png)

See the [mask and controls with cables fitted](prototype/masked.png),
the [back of the board](prototype/back.png), the
[angled view with both BNC cables fitted](prototype/plugged.png) and the
[connector edge](prototype/plugged-edge.png). Both BNC cables exit along
the same edge as the USB-C and RJ45 cables.
The KiCad views show all 189 fitted parts using library models and
[simplified bodies](board/OptiSync.3dshapes) for visibility checks.
The plugs are illustrative. Check fit with the actual cables and use the
[placement file](board/manufacturing/CPL.csv) and footprints for assembly.
LED references and cathode bars identify physical parts. Firmware assigns
their functions.

## What the design checks establish

- [ERC](prototype/ERC.rpt) and [refilled DRC with schematic parity](prototype/DRC.rpt)
  passed in KiCad 10.0.5. Four copper layers provide two signal layers,
  a ground plane and a 3.35 V nominal logic plane. All 189 fitted components
  are on the front. Review USB full-speed impedance, clock and latch
  ringing, regulator switching loops and battery fault behavior on hardware.
- The [simulation](simulation/results.json) integrates light over each
  exposure. At the default 100 µs slot the modeled 95th percentile relative
  timing errors were 2.87 µs at 500 µs exposure and 7.82 µs at 1 ms. These
  numbers assume linear, calibrated light measurements with 1% Gaussian
  noise. The 250 µs slot at 2.5 ms and 500 µs slot at 0.5 ms exceeded 10 µs
  worst mean error in this sweep. Use the standard profile first.
- Five synthetic image cases decoded 24/24 frames each, including separate
  horizontal and vertical 60° views at 5 m with 5,924 px focal length. The
  saturated and dim 10 m / 75° cases decoded none. Gain is an input to
  the model. Actual radiant intensity, diffuser loss, lens response,
  infrared sensitivity and cable shadows remain unmeasured.
- Four further synthetic 5 m views at ±60° decoded 256/256 frames at
  500 and 1,000 fps with pulse calibration, ±20% emitter variation,
  a background gradient, one pixel of smear and 2 DN noise. Blocking
  a reference produced no reading. The dim and saturated limits above
  still apply. These images assume sufficient received light in each band.
- For a three-board chain, the model sweeps ±33 ppm clocks, up to 20 m of
  cable, driver and receiver delays and input sampling phase. Peak latch
  skew was 0.876 µs before optical delays. Check both colors and both
  transitions with three photodiodes before claiming 1 µs performance.
  The modeled USB load excluding charge is 116 mA for standalone default
  red and 432 mA for a fully boosted dual-bank leader with termination.
  These estimates assume 85 mA for electronics, 4.1 V SYS and 85% converter
  efficiency. Start at default gain and measure USB current, supply dips
  and charger temperature before using high gain on both banks.
- The paired trace tests rejected a planted offset, frame loss, duplicate
  and slip. Missing evidence was inconclusive. The optical code cannot
  authenticate a run, distinguish whole wraps by itself or prove that a
  stationary obstruction is an unlit LED. Confirm the common run, lock
  and point visibility independently.

## Intended use

Place one target in the cameras' common field of view. If the views do not
overlap, place a synchronized target in each view. Start the pattern before
recording, leave it running throughout the test and compare the saved images
afterwards. Each board can run on its own battery or USB-C power.

```text
     Cameras 1 and 2              Camera 3              Camera 4
            |                         |                     |
       see target A              see target B          see target C
            |                         |                     |
       [ A · leader ]============= [ B ]================= [ C ]
            |           up to 10 m          up to 10 m
            | BNC digital timecode
            v
       Audio recorder DIN
```

The target runs independently of the camera trigger generator. It measures
relative timing. Camera triggering, UTC, GPS and wireless synchronization
are outside Rev B.

## Operating envelope

| Parameter | Rev B target |
| --- | --- |
| Camera type | Global shutter, 30–1,000 fps |
| Priority exposures | 500 µs and 1,000 µs where the camera supports them |
| Additional exposures | 50–100 µs and 2–5 ms with suitable timing profiles. Explore 10 µs |
| Distance | 0.5–5 m, with 10 m as a stretch goal |
| Angle from board normal | Up to 60° horizontally or vertically. Explore 75° |
| Lighting | Dark laboratory, infrared illumination and ordinary indoor light. Explore outdoor shade |
| Relative camera timing | ≤50 µs absolute error at the 95th percentile, ≤10 µs error in the mean offset over a stable recording |
| Optical skew between boards | ≤1 µs from earliest to latest corresponding light transition |
| Digital timing into audio | ≤5 µs target for the sampled electrical reference, with analog path delay measured separately |
| Readability | ≥99% of frames under nominal conditions. Detect single-frame offsets, drops and duplicates |

Qualify combinations of lens, sampling scale, distance, angle, exposure,
gain and illumination separately. A viewing-angle rating alone cannot
establish that a camera can separate neighboring LEDs. Report the conditions,
number of unreadable frames and uncertainty alongside each result.

## PCB and optics

| Item | Rev B implementation |
| --- | --- |
| Board | 150 × 100 mm, rounded corners, four-layer 1.6 mm FR4 |
| Assembly | Top-side placement including the two BNC and two RJ45 jacks |
| Optical face | Green solder mask with optional dark front mask, minimal markings, no tall components in the viewing cone |
| Emitters | Independently controlled visible red and 850 nm infrared LEDs, wide-angle 0603 red and 1206 IR packages |
| Array | Interleaved 12 × 6 grid at 11 × 10 mm pitch. Each wavelength gets 16 counter LEDs, 16 timing LEDs and four reference LEDs |
| Identification | Two extra asymmetric board ID lights per wavelength, ID 1–3 |
| Controller | RP2040, external flash, 10–20 ppm crystal, USB-C data and power, SWD access |
| LED drive | Five MBI5124GP-B drivers, four for code and one for the twelve references and ID lights |
| Mounting | Four M3 holes, provision for a removable diffuser mask and rear strap plate with ¼″-20 bolt clearance |

The 76 emitters include a 72-LED grid and four outboard ID lights. Check for obstruction
by the two BNC jacks, two RJ45 jacks, plugs, cables and diffuser walls at
both extremes of the viewing cone. Test the bare board first. Compare a
removable mask with separate 6–10 mm diffuser windows for contrast, light
loss and spill between positions.

Load the next LED pattern while the current one is visible. Apply the new
pattern with a common hardware latch. Measure driver skew and turn-on and
turn-off delays at the LEDs. Avoid multiplexing and brightness PWM during
measurement. Provide separate current adjustment for the red and IR counter
and timing groups. A 100 µs timing pulse and a counter LED lit throughout
a 1 ms exposure differ tenfold in illuminated time.

## Optical timing

One LED advances through 16 positions. A 16-bit Gray counter advances once
per sweep, changing one counter bit at the boundary. The camera integrates
the illuminated positions over its exposure. The position and brightness of
the two ends of the resulting trail can reveal sub-slot timing when the
image is calibrated and unsaturated.

| Profile | Time per position | Sweep | Exposure range to test |
| --- | ---: | ---: | ---: |
| Ultra-fast | 10 µs | 160 µs | 10–100 µs |
| Fast | 50 µs | 800 µs | 50–500 µs |
| Standard, default | 100 µs | 1.6 ms | 100–1,000 µs |
| Slow | 250 µs | 4 ms | 500–2,500 µs |
| Extended | 500 µs | 8 ms | 1–5 ms |

At the default rate the optical counter repeats every **104.8576 s**
(65,536 sweeps × 1.6 ms). Track wraps using recording continuity or a
matching digital record. Report ambiguity when more than one alignment
fits the evidence. A single isolated image cannot establish the run or
the number of elapsed wraps.

Support red only, IR only, both wavelengths displaying the same pattern,
and an experimental precision mode with the timing sweeps offset by half
a slot. In IR-only operation, suppress all visible indicators, including
during startup and charging. Verify camera sensitivity and filter compatibility.

Keep reference lights predictable during acquisition. Reuse them for
status and controls outside acquisition. Confirm orientation, board ID and
bit order against the observed sequence. Test whether additional markers
or check bits are necessary. Never infer that a missing LED is off.

## Wired synchronization and audio

- **Three identical boards.** Set SW7 to S (standalone), L (leader) or
  F (follower). Use straight-through Ethernet patch cables in a linear
  chain. SYNC 1 (J4) and SYNC 2 (J5) share both signal pairs. Either
  jack works at either end of a link. They carry no Ethernet, PoE or
  board power.
- **Two differential pairs.** Use RS-485 signaling for a hardware timing
  edge and a separate data stream. Send the next state in advance. Define
  cable pinout, ground reference, end termination, startup and fault behavior
  before schematic release. Check skew across two 10 m spans.
- **Loss of lock.** When timing or data validity expires, suppress valid
  codes, signal the fault and mark the affected interval invalid. Resume
  only after verifying the leader's run, counter and timing. A follower
  must never silently become a standalone source.
- **Two independently configurable BNC outputs.** Default DOUT1 to encoded
  timecode and DOUT2 to the optical sweep marker. Provide buffered 3.3 V
  logic with selectable 5 V, polarity control, defined startup state, ESD
  and short-circuit protection. Design for high-impedance inputs. Evaluate
  isolation if grounding or noise tests warrant it.
- **Digital format.** Prioritize a compact self-clocking OptiSync protocol
  with a precisely timed leading edge, counter, profile, repeated run ID and
  checksum. Start with a 10 ms packet interval and test arbitrary clip starts.
  Additional output modes include PPS, periodic pulses and OpenUSG
  `counter-v1` compatibility. Keep recording triggers separate.

Record the digital signal on a sampled input. For example, the
[Avisoft UltraSoundGate 1216H](https://www.avisoft.com/usgmanual_1216H.pdf)
stores DIN state in 16-bit samples. At 375 kHz each sample spans 2.67 µs.
Measure the delay from the digital edge to the analog recording path for
each setup before interpreting audiovisual offsets.

## Power and controls

- Operate from USB-C alone or a removable protected 1S LiPo. Start with
  2,000 mAh. Target at least six hours on one wavelength and four hours
  combined at normal brightness. Support continuous operation on a suitable
  USB supply and uninterrupted switchover with a charged battery.
- Use a two-pin JST PH battery connector (pin 1 positive, pin 2 ground)
  and a separate pack-mounted NTC temperature sensor. Verify pack polarity,
  cell limits, sensor curve and thermal contact. Inhibit charging with
  missing or invalid temperature sensing. Include reverse-polarity protection.
- Use the [BQ24075](https://www.ti.com/lit/ds/symlink/bq24075.pdf) for power-path charging. Check downstream voltage limits, USB current
  availability, peak LED loads and thermal dissipation. Allow charging
  with the instrument off. Use the power switch as a control input.
- The power slider is on the right edge, with ON toward the LED field.
  The left column has RUN, MODE, +, − and BOOT (BOOTSEL) from top to
  bottom. The role slider sits beside USB-C. Use USB serial for
  full configuration, including startup behavior and timing intervals.
- By default, start with saved settings and a fresh run ID. Followers
  wait for lock. USB connection changes must leave timing uninterrupted.
  The leader controls timing and start/stop. Allow compatible local
  wavelength and brightness overrides.
- Provide dark, all-on, checkerboard, individual LED and automatic
  calibration modes. Test the worst-case all-on current separately.
  A recording may begin at any time without a calibration sequence.

## Qualification plan

1. **Simulate before layout.** Integrate light over actual exposure windows.
   Sweep start phase, frame rate, profile, rollover, exposure, gain, blur,
   saturation, noise, distance, angle, occlusion and wavelength response.
   Include cameras at 500 and 1,000 fps, short clips, multiple targets,
   missed frames and deliberate offsets. Check phase-locked sampling and
   cases where two different exposures produce indistinguishable images.
2. **Review the evidence.** Demonstrate automatic detection, optional manual
   regions, orientation, ID and timing recovery. Report exposure start,
   midpoint and duration separately. Use start for synchronization and
   midpoint for motion analysis. Require zero false passes in the fault
   suite. Return **inconclusive** when evidence is insufficient. Review
   results before committing to LED count, placement or drivers.
3. **Design and quote.** Use KiCad 10. Run electrical and design-rule checks
   with zone refill and schematic parity. Verify part identities, footprints,
   ratings and live JLCPCB assembly stock. Cross-check BOM, placements,
   rotations, drills and Gerbers. Compare five and ten assembled boards,
   including variants with hand-fitted connectors or fewer controls.
4. **Build and qualify.** Plan for C/C++ with the Pico SDK, PIO and DMA.
   Expose supply, current, driver, sync, BNC and SWD test points. Provide
   USB self-test. Compare optical edges with photodiodes on a common
   oscilloscope. Exercise disconnects, resets, low battery and USB changes.
   Compare ultrasonic recordings with the board off, idle, running and
   charging. Check for interference through cables and grounds.
5. **Preserve results.** Associate each board ID and hardware revision with
   measured clock, timing and brightness corrections. Retain firmware and
   calibration versions. Report offsets, jitter, drift, drops, duplicates,
   coverage and audio sample correspondence with pass, fail or inconclusive
   verdicts. Keep the host analysis independent of any camera recorder.

## Manufacturing budget

The [Rev B estimate](board/manufacturing/Estimate-USD.csv) uses the dated
[JLCPCB stock snapshot](board/manufacturing/catalog.json), [quantity allowances](board/manufacturing/JLCPCB-allowances.csv)
and [Economic assembly rates](https://jlcpcb.com/help/article/pcb-assembly-price).
The [line items](board/manufacturing/Component-costs-USD.csv) show the price break,
extra parts and feeder charge for each part number. All 41 codes covered ten
boards when checked. No parts are reserved.

| Quantity | Installed parts each | Extra parts each | Bare PCB per lot | Assembled each | Lot total |
| --- | ---: | ---: | ---: | ---: | ---: |
| 3 | $11.81 | $1.27 | $34 | $49.77 | $149.32 |
| 5 | $11.07 | $0.71 | $34 | $33.97 | $169.86 |
| 10 | $10.10 | $0.34 | $40 | $24.22 | $242.15 |

These are planning figures for green 1.6 mm FR4, lead-free HASL and top-only
assembly. The bare board allowances use a [four-layer example](https://jlcpcb.com/blog/reduce-pcb-assembly-cost-prototype)
and [area pricing](https://jlcpcb.com/news/discount-on-quality-4-layer-pcbs).
Check finish, process eligibility, part minimums and inspection tiers in the
cart. Budget 14 extended SMT feeders ($42.98 per lot), manual soldering for
42 through-hole joints and a combined X-ray allowance for three QFNs.
The three-board scenario assumes five bare boards, three assembled and
$4.92 per assembled board for inspection. The larger lots use $2.46 each.
Shipping, tax, battery, sensor, cables and mechanics are excluded.

The default BOM and CPL include all parts. Optional pairs under
`board/manufacturing` omit J4–J7 (`hand-jacks`), SW1 and SW7
(`hand-sliders`), or all six plus J2 (`hand-all-seven`). Install the
omitted parts before use. Hand costs use catalog parts prices and exclude
labor and separate shipping. The USB-C shield still requires soldering.

### Rev B components

- [C23](https://datasheet.octopart.com/CL31A226KAHNNNE-Samsung-Electro-Mechanics-datasheet-182024232.pdf)
  now uses the same 22 µF 1206 as C28–30. Its typical bias curve suggests
  about 15 µF at 4.2 V. [C22](https://www.besenchips.com/pdf-d7/CL10A475KO8NNNC.pdf)
  uses 4.7 µF 0603, about 2.4 µF typical at 5 V. Check both on hardware.
  The main SYS route is wider and U6 and U8 have additional ground returns.
  R23 senses SW1's output to avoid driving the ADC with the unit off.

- Four [ESD441](https://www.ti.com/lit/ds/symlink/esd441.pdf) diodes
  protect the USB data pair and two logic outputs. The two
  [THVD1450DGKR](https://www.ti.com/product/THVD1450/part-details/THVD1450DGKR)
  transceivers use their integrated bus protection. Test the assembled
  device for ESD immunity, hot plugging and pulse integrity.
- The [HRO USB-C socket](https://jlcpcb.com/partdetail/TYPE-C-31-M-12/C165948)
  uses a local footprint with four shield slots. J2 is a right-angle
  [JST PH](https://www.jst.com/wp-content/uploads/2021/08/ePH-new.pdf)
  S2B-PH-K-S (C173752). Pin 1 is positive on the left in the front view.
  Check cable polarity before connecting a pack.
  J4 and J5 use [BXCONN](https://datasheet.lcsc.com/datasheet/pdf/caedb6eb666ee5a7471d144b02e2a37d.pdf?productCode=C53699807).
  J6 and J7 use [DOSIN-801-0038](https://datasheet.lcsc.com/datasheet/pdf/1d148111d892635c73320c503fd2f7b7.pdf?productCode=C709673)
  right-angle jacks. Use C709673 for both.
- The [KT-0603R](https://jlcpcb.com/partdetail/Hubei_KENTOElec-KT0603R/C2286)
  keeps the red LED centers and nominal 120° beam. Retest brightness,
  angular response and diffuser spacing at the actual drive currents.
- The [GD25Q16E](https://jlcpcb.com/partdetail/2808556-GD25Q16ESIG/C2693492)
  retains 2 MiB capacity and the quad-read protocol used by the
  [Pico SDK boot stage](https://github.com/raspberrypi/pico-sdk/blob/2.2.0/src/rp2040/boot_stage2/boot2_w25q080.S).
  Verify cold boot, watchdog restart, BOOTSEL recovery and settings save
  on a sample before making a batch.

## Rev B connections and bring-up

1. Use [the Rev B order files](order/Rev-B/) or regenerate the complete
   set in `build/order` with `tools/export`.
   Upload the Gerber ZIP for fabrication and the two CSV files for top-side
   assembly. Review the placement preview against the native layout. The CPL
   adjusts the USB-C, JST, power slider, RJ45 and BNC origins. Both BNCs use 180° in the CPL.
   The signal pins face inboard and the 2 mm stake holes sit closer to the edge.
   Check that all four jacks, USB-C and J2 open toward the bottom edge. Verify
   J2 polarity, both LED cathodes, IC pin 1, diode orientation, paste,
   slide switch contacts and slots. Verify connector fit with samples.
   Use the Gerber ZIP, BOM and CPL from the same commit. Check for 189
   top parts including five through-hole parts. Both LED banks have the
   cathode toward the controls. The red part uses a different supplier
   pad numbering convention from the IR part. Check K against the PCB.
   BNC centers are 28 mm apart. Two [14.5 mm collars](https://landing.rayfast.com/wp-content/uploads/2024/01/BNC.pdf#page=2)
   leave 13.5 mm nominal clearance. Two 19 mm bodies leave 9 mm. Check the
   full boots and access to the bayonet locks on a sample.
2. Start on a current-limited 5 V USB-C supply rated for at least 500 mA.
   Leave the cell disconnected and JP1 open. The
   [BQ24075](https://www.ti.com/lit/ds/symlink/bq24075.pdf) has SYSOFF grounded
   and is strapped for USB500. The SYS rail can approach USB voltage.
   The board does not negotiate a larger supply or implement legacy
   host pre-enumeration current control. Check SYS, the
   [TPS63070](https://www.ti.com/lit/ds/symlink/tps63070.pdf) output and
   the RP2040 core rail before loading firmware. SW1 controls the regulator.
   Keep external wiring disconnected until reset levels are checked.
3. J2 accepts only a protected 1S, 4.2 V full-charge pack with pin 1
   positive. J3 is a pair of solder holes for a pack-mounted 10 kΩ NTC.
   Verify the pack data sheet, thermistor curve, contact, polarity, fault
   response, thermal limits and Q1/Q2 reverse protection with a battery
   simulator. Check C23 effective capacitance at 4.2 V against the charger
   requirement of 4.7–47 µF. The nominal charge setting is about 405 mA. Leave JP1 open
   until those tests pass. Closing JP1 enables charging even with SW1 off.
   Do not substitute a fixed resistor for the sensor.
4. Use **one leader** on a straight-through linear chain. Close both JP2
   and JP3 on each end board only. Leave both open on the middle board.
   J4 and J5 are parallel. Pins 1/2 carry timing A/B, 3/6 state A/B,
   and 4/5/7/8 ground. Each board has its own supply. Use only these
   dedicated ports, never LAN or PoE. Check ground potential first.
5. J6 and J7 are non-isolated, series-limited logic outputs. Use compatible
   high-impedance digital inputs. Do not use 50 Ω termination or a microphone
   input. To select USB VBUS levels on J6, remove R38 before bridging JP4.
   On J7, remove R42 before bridging JP5. **Never install both sources on
   one output.** The higher level needs USB power. Check voltage and
   polarity before attaching a recorder.
6. Start with the bare target. The optional [mask](prototype/mask.dxf)
   has 6 mm windows, and the [rear plate](prototype/backplate.dxf) has
   strap slots and a clearance hole for a captive ¼″-20 bolt. The PCB
   has a 6 mm wide, 9 mm deep recess with a flared entry. The face of J2
   sits nominally 0.05 mm from the recess. The matching plate cutout lets
   the wires turn behind the board. The render assumes 1.2 mm diameter
   wires with a 4.5 mm bend radius, leaving 0.75 mm between the outer
   bend and the board outline. Check your cable and
   enclosure before cutting the plate. DXF units are mm. Use insulating
   spacers clear of through-hole pins and the
   drivers. Allow space for battery swelling and strain relief. Check
   oblique views with actual cables fitted, especially from the lower
   edge. The plates have not been fabricated. A 6 mm window at 60°
   has only 1.73 mm of depth before even a centered ray hits the wall.
   Keep the scattering surface flush with the opening. Use insulating
   spacers with clearance for the BNC tails and captive fastener.

TP1–5 expose the five current settings. TP6–10 are SWCLK, SWDIO, RESET_N,
ground and logic supply respectively. TP11–14 are shift data, clock,
latch and blank. TP15–20 are VBUS, SYS, BAT, TS, CHG_N and regulator enable.
TP21–24 are T_P, T_N, D_P and D_N. TP25–29 are EDGE_IN, DRIVE, RX, TX
and EDGE. TP30–31 are DOUT1/2. The TP numbers are printed beside the
pads on the component side. Verify the S, L and F positions of SW7
by continuity before using a chain.
Firmware accepts 1–2 or 1–3 for standalone, 2–3 for leader and
2–4 or 3–4 for follower. Verify the USB status after each change.

## Reproduce the checks

Run `tools/check` from the repository root with [uv](https://docs.astral.sh/uv/)
and Bash installed. It uses the pinned Python 3.13 environment and `uv.lock`
for the audit, lint, tests, prototype checksums and simulations. The host
protocol test uses Zig from the development group. The first run downloads
dependencies. Keep `.venv` and the uv cache for offline use after reboot.

```sh
tools/check
UV_OFFLINE=1 tools/check
uv run --locked python -m tools.audit  # PCB and order checks only
```

These checks leave the board and order files untouched. They use the dated
catalog and reviewed supplier pad offsets in the repository. Pass
`--stock snapshot.json` or `--eda C173752.eda` to check newer inputs.
Run `tools/check --kicad` to also resolve the external 3D models. This
requires KiCad 10 and its model library. The wrapper accepts `KICAD_APPDIR`
or `KICAD_APPIMAGE` and defaults to `~/apps/kicad/kicad` when no native
CLI is on PATH. For native installations set `KICAD10_3DMODEL_DIR` if
the models are outside `/usr/share/kicad/3dmodels`.

To **regenerate** exports or build firmware, install the corresponding
native tools separately. The firmware build uses the Pico SDK with its
TinyUSB submodule, CMake and Arm GCC. The tested SDK was 2.2.0 with GCC 13.3.

```sh
uv run --locked tools/with-kicad tools/export
uv run --locked python tools/mount.py
export PICO_SDK_PATH=/path/to/pico-sdk
cmake -S firmware -B build/fw -DPICO_BOARD=pico -DPICO_NO_PICOTOOL=1
cmake --build build/fw
```

The export and mount scripts regenerate the review files under `build/review` and
the BOM and CPL under `board/manufacturing`. After reviewing a new export,
copy all three files from `build/order` into `order/Rev-B` together and
refresh the matching review archive and checksums in `prototype/`.
To refresh prices, run
`uv run --locked python tools/parts.py build/review/netlist.xml board/manufacturing/catalog.json`
and repeat the export. Refresh the minimum and extra quantities from JLCPCB
for any changed codes in `JLCPCB-allowances.csv`. Only public C numbers go to PCBParts. Recheck
identity, stock and price breaks before quoting.

## Firmware and recording

For Rev B, hold BOOT during power-up and copy [firmware 0.2](prototype/OptiSync-B.uf2)
onto the RP2040 boot volume. Use `optisync usb /dev/ttyACM0 test` to
read status, the switched rail estimate `sys_mV` and the CRC check value 29b1.
It tracks battery voltage under load only with USB removed. Use TP17
for the actual BAT rail during USB operation. This is a
diagnostic. Verify the board visually and with
a scope. A role change stops the engine. RUN toggles it. While stopped,
MODE cycles wavelengths and +/− select gain presets. The default is
standalone operation when set by the switch, red, ID 1, standard profile
and automatic startup. Save IR-only settings before light-sensitive use.

Send one command per line over USB CDC. Use `stop` before editing, `save`
to persist settings, then `start`. The last 4 KiB flash sector stores
one checksummed record. Invalid records load defaults. Check settings
after an interrupted save.

| Command | Argument |
| --- | --- |
| profile | 0–4 in ascending slot duration |
| board | 1, 2 or 3, unique per target |
| bank | 1 red, 2 IR, 3 both, 4 staggered. Stagger requires ≥50 µs |
| gain | 0–15 bit mask boosting red counter, red timing, IR counter, IR timing in that order. Default 10 |
| mode | 0 normal, 1 dark, 2 all, 3 checker, 4 individual, 5 auto calibration, 6 pulse calibration. Use standalone for tests |
| led | 0–75 in schematic order |
| out1, out2 | 0 timecode, 1 sweep, 2 PPS, 3 periodic, 4 counter-v1, 5 idle |
| period | 20–100000000 µs, multiple of 10 |
| invert | Bit 0 for DOUT1 and bit 1 for DOUT2 |
| auto | 0 wait after boot, 1 start |
| status, test, start, stop, save | No argument |

The hardware engine shifts 80 bits per update at 10 MHz. Two DMA buffers
per stream feed PIO. A leader emits a timing edge every 10 ms and
announces the next epoch via 1 Mbaud 8N1. A follower waits for three
consistent announcements and then aligns to each epoch edge. It blanks
on invalid data or timeout and waits for a new lock. Exclude start,
relock and fault intervals from analysis. Verify timeout response,
inter-board drift within each 10 ms, worst-case USB traffic and setup
margin on a scope. A missing edge may leave the last state visible
until the watchdog logic detects the fault.

OptiSync DIN packets start with 80 µs high and 40 µs low. Each bit uses
two 20 µs halves, high-low for zero and low-high for one, LSB first per
byte. The packet contains 0x4F, 0x10 OR profile, a nonzero 64-bit run
ID and 32-bit epoch number (both little endian), then big-endian
CRC-16/CCITT-FALSE of the first 14 bytes. The leading edge marks the
epoch. The wired UART uses bit 3 of the profile byte for stagger and
recalculates the CRC. The alternative counter-v1 format uses its own
500 ms cadence. There is no acoustic emitter. The audio path uses the
recorder's sampled digital input and a separately measured analog delay.

## Analyze recordings

Use stationary Mono8 arrays, an HDF5 dataset selected by `--dataset`, or
video readable by OpenCV. Keep a fixed camera, exposure and gain for each
calibration. First find centers from a moving code. Use `--roi X Y W H`
to separate multiple boards, or supply 38 x,y pairs in driver order.
Record individual LEDs at the **same current setting** as acquisition
and concatenate the calibration frames. Avoid saturation. All-on and
automatic tests force low current, so use them for low-gain settings only.
Repeat for each camera. Use `--bank ir` and optionally `--stagger` for IR.

For 500 or 1,000 µs exposures with the standard 100 µs slot, prefer
`mode 6`. This holds the counter and references on and keeps the timing
sweep pulsed at the acquisition gain. In standalone mode, send `stop`,
`mode 6`, then `start`. Record at least 64 steady frames and keep the
same illumination and settings. Restore `mode 0` while stopped before
recording. Do not mix calibration frames into a measured run.
Use the normal preview to register points, then run
`optisync trace pulse.npy --points a.csv --calibrate 500 --pulsed --board 1 > gain-a.json`
in place of the singles command below. Substitute the actual exposure.
Confirm that every timing position reaches a full pulse and returns dark.

```sh
optisync trace preview.npy --save-points a.csv > preview.json
optisync trace singles.npy --points a.csv --calibrate 500 --board 1 > gain-a.json
optisync trace a.npy --points a.csv --calibration gain-a.json > a.json
optisync compare a.json b.json --fps 1000 --bound 2000 --common-run
optisync audio din.wav --channel 0 --bit 0 --trace a.json --fps 1000
```

Optical timestamps are modulo the profile repeat interval. The bound
is independent evidence in µs, smaller than half that interval. Specify
`--common-run` only after confirming the same run and uninterrupted lock.
Pass requires calibrated traces, ≥99% paired coverage, no detected
discontinuity and all corresponding starts within tolerance. The mean,
95th percentile, drift and midpoint are separate statistics. A pass on
one clip does not certify the instrument. Use `--delay` during calibration
for measured optical latency and `--ppm` for the measured leader clock
error. DIN mapping requires a unique optical wrap inside a continuous
run of valid packets. For audio, positive `--delay` adds measured analog
lag in µs to the reported sample location.

For three-board captures, export common-scope transition times as CSV
with columns `leader_us,b_us,c_us,bnc_us,din_us` and run
`uv run --locked python tools/bench.py capture.csv --period 10000 --boards A,B,C --firmware 0.2`.
Use corresponding transitions with a known period. Measure both edge
polarities, supply variation, missing cable behavior, ultrasonic
interference and battery runtime separately.
