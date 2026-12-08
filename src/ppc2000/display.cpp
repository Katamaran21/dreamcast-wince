/* Original Pocket PC logical display on Dreamcast VGA, RGB565. */
#include <windows.h>
#include <objbase.h>
#include <winddi.h>
#include <gpe.h>
#include <pkfuncs.h>

BOOL GPEEnableDriver(ULONG, ULONG, DRVENABLEDATA *, PENGCALLBACKS);

/* GPE supplies DllMain and the format tables. No DirectDraw HAL is present. */
void RegisterDDHALAPI() {}

static ULONG s_masks[3] = {0xf800, 0x07e0, 0x001f};
static GPEMode s_mode = {0, 240, 320, 16, 60, gpe16Bpp};


static void *MapPhysical(DWORD address, DWORD bytes)
{
    void *result = VirtualAlloc(NULL, bytes, MEM_RESERVE, PAGE_NOACCESS);
    if (result && !VirtualCopy(result, (void *)(address >> 8), bytes,
                              PAGE_READWRITE | PAGE_NOCACHE | PAGE_PHYSICAL)) {
        VirtualFree(result, 0, MEM_RELEASE);
        return NULL;
    }
    return result;
}

class DreamcastGPE : public GPE
{
    BYTE *m_bits;
    BYTE *m_video;
    volatile DWORD *m_regs;
    volatile LONG m_changed;
    HANDLE m_thread;
    int m_x, m_y, m_hotX, m_hotY, m_cx, m_cy;
    BOOL m_shape, m_drawn;
    BYTE m_and[512], m_xor[512];
    WORD m_saved[4096];

    void Present()
    {
        int y, x;
        if (!m_bits || !m_video) return;
        /* Two source pixels become three destination pixels. */
        for (y = 0; y < 480; ++y) {
            WORD *source = (WORD *)(m_bits + (y * 2 / 3) * 480);
            WORD *dest = (WORD *)(m_video + y * 1280) + 140;
            for (x = 0; x < 120; ++x) {
                dest[x * 3] = dest[x * 3 + 1] = source[x * 2];
                dest[x * 3 + 2] = source[x * 2 + 1];
            }
        }
    }
    static DWORD WINAPI Refresh(LPVOID parameter)
    {
        DreamcastGPE *driver = (DreamcastGPE *)parameter;
        for (;;) {
            if (InterlockedExchange((LPLONG)&driver->m_changed, 0)) driver->Present();
            Sleep(25);
        }
        return 0;
    }
    void Changed()
    {
        m_changed = 1;
        if (!m_thread) Present();
    }

    void CursorOff()
    {
        int x, y;
        if (!m_drawn) return;
        for (y = 0; y < m_cy; ++y) {
            int sy = m_y - m_hotY + y;
            if (sy < 0 || sy >= s_mode.height) continue;
            WORD *row = (WORD *)(m_bits + sy * 480);
            for (x = 0; x < m_cx; ++x) {
                int sx = m_x - m_hotX + x;
                if (sx >= 0 && sx < s_mode.width)
                    row[sx] = m_saved[y * 64 + x];
            }
        }
        m_drawn = FALSE;
        Changed();
    }
    void CursorOn()
    {
        int x, y;
        if (!m_shape || m_x < 0 || m_y < 0 || m_drawn) return;
        for (y = 0; y < m_cy; ++y) {
            int sy = m_y - m_hotY + y;
            if (sy < 0 || sy >= s_mode.height) continue;
            WORD *row = (WORD *)(m_bits + sy * 480);
            for (x = 0; x < m_cx; ++x) {
                int sx = m_x - m_hotX + x;
                int index = y * 8 + x / 8;
                BYTE bit = (BYTE)(0x80 >> (x & 7));
                if (sx < 0 || sx >= s_mode.width) continue;
                m_saved[y * 64 + x] = row[sx];
                row[sx] = (WORD)((row[sx] & ((m_and[index] & bit) ? 0xffff : 0)) ^
                                  ((m_xor[index] & bit) ? 0xffff : 0));
            }
        }
        m_drawn = TRUE;
        Changed();
    }
public:
    DreamcastGPE() : m_bits(NULL), m_video(NULL), m_regs(NULL), m_changed(1), m_thread(NULL), m_x(-1), m_y(-1),
                    m_hotX(0), m_hotY(0), m_cx(0), m_cy(0), m_shape(FALSE), m_drawn(FALSE)
    {
        m_pMode = &s_mode;
        m_nScreenWidth = s_mode.width;
        m_nScreenHeight = s_mode.height;
        m_bits = (BYTE *)VirtualAlloc(NULL, 240 * 320 * 2, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
        m_video = (BYTE *)MapPhysical(0x05000000, 0x96000);
        m_regs = (volatile DWORD *)MapPhysical(0x005f8000, 0x1000);
        if (m_bits && m_video && m_regs) {
            memset(m_bits, 0, 240 * 320 * 2);
            memset(m_video, 0, 0x96000);
            m_pPrimarySurface = new GPESurf(240, 320, m_bits, 480, gpe16Bpp);
            m_regs[0x50 / 4] = 0;            /* FB_R_SOF1 */
            m_regs[0x54 / 4] = 0;            /* FB_R_SOF2 */
            m_regs[0x5c / 4] = 0x00177d3f;   /* 320 DWORDs by 480 lines */
            /* Define the complete 640x480 VGA scanout. REIOS leaves the
               reset video origin in place, which crops the top and left. */
            m_regs[0xd0 / 4] = 0x00000100;   /* SPG_CONTROL, progressive VGA */
            m_regs[0xd8 / 4] = 0x020c0359;   /* SPG_LOAD, 525 x 858 */
            m_regs[0xd4 / 4] = 0x007e0345;   /* SPG_HBLANK */
            m_regs[0xdc / 4] = 0x00280208;   /* SPG_VBLANK */
            m_regs[0xe8 / 4] = 0x00000100;   /* VO_CONTROL, blank_video=0 */
            m_regs[0xec / 4] = 0x000000a8;   /* VO_STARTX, zero VGA offset */
            m_regs[0xf0 / 4] = 0x00280028;   /* VO_STARTY */
            m_regs[0xf4 / 4] = 0x00000400;   /* SCALER_CTL, 1:1 */
            m_regs[0x44 / 4] = 0x00800005;   /* FB_R_CTRL, 27 MHz RGB565 */
            Present();
            m_thread = CreateThread(NULL, 8192, Refresh, this, 0, NULL);
            RETAILMSG(1, (L"DC PPC2000: 240x320 display ready in 640x480 VGA\r\n"));
        } else {
            RETAILMSG(1, (L"DC CE3: framebuffer mapping failed, error %u\r\n", GetLastError()));
        }
    }
    SCODE BltPrepare(GPEBltParms *p)
    { CursorOff(); p->pBlt = &GPE::EmulatedBlt; return S_OK; }
    SCODE BltComplete(GPEBltParms *) { CursorOn(); Changed(); return S_OK; }
    SCODE Line(GPELineParms *p, EGPEPhase phase)
    {
        if (phase == gpePrepare) { CursorOff(); p->pLine = &GPE::EmulatedLine; }
        else if (phase == gpeComplete) { CursorOn(); Changed(); }
        else if (phase == gpeSingle) { CursorOff(); SCODE result = EmulatedLine(p); CursorOn(); Changed(); return result; }
        return S_OK;
    }
    SCODE AllocSurface(GPESurf **surface, int cx, int cy, EGPEFormat format, int flags)
    {
        if (flags & GPE_REQUIRE_VIDEO_MEMORY) { *surface = NULL; return E_OUTOFMEMORY; }
        *surface = new GPESurf(cx, cy, format);
        if (!*surface || !(*surface)->Buffer()) { delete *surface; *surface = NULL; return E_OUTOFMEMORY; }
        return S_OK;
    }
    SCODE SetPointerShape(GPESurf *mask, GPESurf *, int hx, int hy, int cx, int cy)
    {
        int y;
        CursorOff();
        m_shape = FALSE;
        if (!mask) return S_OK;
        if (cx < 1 || cy < 1 || cx > 64 || cy > 64 || mask->Height() < cy * 2)
            return E_INVALIDARG;
        memset(m_and, 0xff, sizeof(m_and));
        memset(m_xor, 0, sizeof(m_xor));
        for (y = 0; y < cy; ++y) {
            memcpy(m_and + y * 8, (BYTE *)mask->Buffer() + y * mask->Stride(), (cx + 7) / 8);
            memcpy(m_xor + y * 8, (BYTE *)mask->Buffer() + (y + cy) * mask->Stride(), (cx + 7) / 8);
        }
        m_hotX = hx; m_hotY = hy; m_cx = cx; m_cy = cy; m_shape = TRUE;
        CursorOn();
        return S_OK;
    }
    SCODE MovePointer(int x, int y) { CursorOff(); m_x = x; m_y = y; CursorOn(); return S_OK; }
    SCODE SetPalette(const PALETTEENTRY *, unsigned short, unsigned short) { return S_OK; }
    SCODE GetModeInfo(GPEMode *mode, int index)
    { if (index) return E_INVALIDARG; *mode = s_mode; return S_OK; }
    int NumModes() { return 1; }
    SCODE SetMode(int index, HPALETTE *palette)
    {
        if (index || !m_bits || !m_regs || !m_pPrimarySurface) return E_FAIL;
        if (palette) *palette = EngCreatePalette(PAL_BITFIELDS, 0, NULL, s_masks[0], s_masks[1], s_masks[2]);
        return S_OK;
    }
    int InVBlank() { return 0; }
};

GPE *GetGPE()
{
    static DreamcastGPE *driver;
    if (!driver) driver = new DreamcastGPE;
    return driver;
}
extern "C" ULONG *APIENTRY DrvGetMasks(DHPDEV) { return s_masks; }
extern "C" BOOL DrvEnableDriver(ULONG version, ULONG bytes, DRVENABLEDATA *data, PENGCALLBACKS callbacks)
{ return GPEEnableDriver(version, bytes, data, callbacks); }
