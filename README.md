# OptiSync

OptiSync is a portable LED target for checking whether high-speed cameras
exposed corresponding frames at the same time. Cameras record the light
pattern. An audio recorder can capture the same clock through a digital
input. This gives an independent check even when every camera saved the
expected number of frames.

**Rev A · hardware specification · pre-prototype.** All performance and cost
figures are design targets. No schematic, layout or manufacturing files have
been released. The next step is to test the optical encoding in simulation
before fixing the LED positions and driver circuitry.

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
are outside Rev A.

## Operating envelope

| Parameter | Rev A target |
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

| Item | Starting design |
| --- | --- |
| Board | 150 × 100 mm, rounded corners, two-layer 1.6 mm FR4, 1 oz copper |
| Assembly | Components on one side where possible. Consider four copper layers if routing or return paths require them |
| Optical face | Low-reflection black finish, minimal markings, no tall components in the viewing cone |
| Emitters | Independently controlled visible red and 850 nm infrared LEDs, initially wide-angle 1206 packages |
| Array | Interleaved 12 × 6 grid at about 12 mm pitch. Each wavelength gets 16 counter LEDs, 16 timing LEDs and four reference LEDs |
| Identification | Asymmetric references for location and orientation, plus a selectable board ID. Allow up to six references per wavelength if needed |
| Controller | RP2040, external flash, 10–20 ppm crystal, USB-C data and power, SWD access |
| LED drive | Four 16-channel constant-current drivers for the 64 code LEDs. Provide separate control for the 8–12 references |
| Mounting | Four M3 holes, provision for a removable diffuser mask and rear battery enclosure with a ¼″-20 tripod insert |

The 72-LED grid is a starting point. If testing calls for 76 LEDs, revise
the placement and reference circuitry before layout. Check for obstruction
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

## Optical timing proposal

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

- **Three identical boards.** Select standalone, leader or follower. Use
  straight-through Ethernet patch cables in a linear chain with two RJ45
  jacks per board. These are dedicated sync ports. They carry no Ethernet,
  PoE or board power. Mark the ports clearly.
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
- Evaluate the [BQ24075 and BQ24074](https://www.ti.com/lit/ds/symlink/bq24075.pdf)
  for power-path charging. Check downstream voltage limits, USB current
  availability, peak LED loads and thermal dissipation. Allow charging
  with the instrument off. Use the power switch as a control input.
- Fit power and role sliders, start/stop, mode, brightness up/down and
  recessed BOOTSEL for the first quote. No display. Use USB serial for
  full configuration, including startup behavior and timing intervals.
- By default, start with saved settings and a fresh run ID. Followers
  wait for lock. USB connection changes must leave timing uninterrupted.
  The leader controls timing and start/stop. Allow compatible local
  wavelength and brightness overrides.
- Provide dark, all-on, checkerboard, individual LED and automatic
  calibration modes. Test the worst-case all-on current separately.
  A recording may begin at any time without a calibration sequence.

## Verification and release plan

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

Target **€10–15 per assembled board** with a ceiling of €20, excluding
battery, enclosure, shipping and taxes. Include fabrication, parts, setup, feeders,
assembly and inspection in the comparison. The budget remains unverified
until complete quotes are available.
