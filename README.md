# Windows CE on Dreamcast

Windows CE 2.12 and Pocket PC 2000 were both tested in **Flycast**, not on physical Dreamcast hardware.

| Port | Latest local kit | Emulator RAM |
| --- | --- | --- |
| Windows CE 2.12 | `DREAMCAST_CE212_RUN_FIXED` | Stock **16 MiB** main RAM; no hardware mod used. |
| Pocket PC 2000 (CE 3.0) | `DREAMCAST_PPC2000_TEST` | **32 MiB RAM mod required**. |

| Windows CE 2.12 Explorer | Pocket PC 2000 Today |
| --- | --- |
| ![CE 2.12 desktop](screenshots/ce212-desktop.png) | ![Pocket PC 2000 Today](screenshots/ppc2000-today.png) |

This source archive includes the port and host tools. Microsoft and Sega SDKs, guest images, and donor firmware are not included. See [build inputs and tests](docs/testing.md).

The Symbol MK500 ports are in [mk500-ports](https://github.com/Katamaran21/mk500-ports).
