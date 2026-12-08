/* Reuse the Dreamcast PVR transport, with all desktop painting done by GWES. */
#include "dcgfx.c"
#include "desktop_adapter.h"

BOOL DesktopGfxInit(void)
{
    s_hwnd = NULL;
    if (!CreateSurfaces())
        return FALSE;
    InitD3D();
    if (!s_bD3dOk)
        return FALSE;
    return GfxInitPageLayer();
}

void DesktopGfxPresent(void)
{
    GfxBlitPage(0, 0, SCREEN_W, SCREEN_H, 0, 0, SCREEN_W, SCREEN_H);
    GfxPresent(0, 0, FALSE);
}

void DesktopGfxInfo(DWORD *fields)
{
    GDISurfaceInfo info;
    HDC dc = GetDC(NULL);
    memset(&info, 0, sizeof(info));
    if (dc && ExtEscape(dc, GETGDIINFO, 0, 0, sizeof(info), (LPSTR)&info) > 0)
    {
        fields[0] = info.physicalAddr;
        fields[1] = info.stride;
        fields[2] = info.width;
        fields[3] = info.height;
    }
    if (dc)
        ReleaseDC(NULL, dc);
}
