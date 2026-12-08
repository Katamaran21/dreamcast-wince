# Dreamcast builds and emulator tests

## Windows CE 2.12

`DREAMCAST_CE212_RUN_FIXED` runs the Microsoft Explorer desktop on an SH-4 kernel. The Flycast hardware configuration uses standard 16 MiB main RAM; the OS image itself contains port changes. The original Explorer, Start menu and native CE applications were exercised in the emulator.

For an existing kit, leave the RAM mod off and run `START_CE212.exe`. The launcher starts minimized; restore the Flycast window to interact. `F12` opens Start. The SHA-256 of the local `NK.bin` is `44aeb246b6c8e3f56a089922a591af2ee5d6b7a52663c31ddd2640631f369a36`.

## Pocket PC 2000

`DREAMCAST_PPC2000_TEST` combines a native Dreamcast SH-4 CE 3.0 kernel with adapted SH-3 Pocket PC modules. Enable the **32 MiB RAM mod** in Flycast and run `START_PPC2000.exe` from the local kit. The port does not target stock 16 MiB RAM.

Cold boot to Today, Start, calculator, the on-screen keyboard, and local apps including Pocket Word and File Explorer were tested. Several small monochrome icons are distorted. Audio, external networking, and savestate restoration are unverified. Guest settings and documents live in RAM. The SHA-256 of the local `NK.bin` is `48d74db5ef218483ef03dc0ea7a61d8dcd61643c139567dbcec1abaf06a5e003`.

## Local Build Inputs

These are research scripts, not a self-contained installer. They expect locally supplied licensed inputs in the original build layout. No SDK content or generated guest ROM is included.

- CE 2.12: the Dreamcast CE SDK and SH toolchain at `D:\wince-dc`, plus Platform Builder 2.12 SH-4 libraries under `vendor/pb212`. See `tools/build_bridge.py` and `tools/build_image.py`.
- Pocket PC 2000: the SH toolchain, Platform Builder 3.0 SH-4 files under `vendor/pb300`, and a matching local Pocket PC 2000 SH-3 donor under `vendor/ppc2000-sh3`. See `tools/build_ce3.py` and `tools/build_ppc2000.py`.
- The host tools use C# and .NET Framework 4. The build scripts use Python 3 and `pefile`. Flycast and boot assets must be supplied separately.
