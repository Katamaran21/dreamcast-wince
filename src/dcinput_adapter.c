/* Expose the raw Maple keyboard and pad independently of the DCWin key queue. */
#include "dcinput.c"
#include "desktop_adapter.h"

static DWORD s_adwPadKeys[8];
static unsigned s_nPadRead, s_nPadCount;
static int s_aPadPrevious[4];
static DWORD s_adwPadRepeat[4];
static DWORD s_dwLastMissingScan;

void DesktopInputInit(void)
{
    DInInit(NULL);
}

void DesktopInputUpdate(void)
{
    unsigned i;
    DWORD now = GetTickCount();
    DWORD discarded;
    /* SDL can attach the host mouse after the SDK's initial hotplug window. */
    if (g_pDi && (!g_pKbd || !g_pMouse) && now - s_dwLastMissingScan >= 2000)
    {
        s_dwLastMissingScan = now;
        IDirectInput_EnumDevices(g_pDi, 0, EnumCb, NULL, 0);
    }
    DInUpdate();
    while (DInNextKey(&discarded)) {}
    s_nPadRead = s_nPadCount = 0;
    for (i = 0; i < 4; ++i)
    {
        if (g_aDpadHeld[i] && (!s_aPadPrevious[i] ||
            (LONG)(now - s_adwPadRepeat[i]) >= 0))
        {
            s_adwPadKeys[s_nPadCount++] = s_adwDpadVk[i];
            s_adwPadRepeat[i] = now + (s_aPadPrevious[i] ? 100 : 400);
        }
        s_aPadPrevious[i] = g_aDpadHeld[i];
    }
    if (DInButtonEdge(DIN_BTN_START))
        s_adwPadKeys[s_nPadCount++] = VK_LWIN;
    if (DInButtonEdge(DIN_BTN_B))
        s_adwPadKeys[s_nPadCount++] = VK_ESCAPE;
    if (DInButtonEdge(DIN_BTN_Y))
        s_adwPadKeys[s_nPadCount++] = VK_RETURN;
}

void DesktopKeyboardState(BYTE *keys)
{
    memcpy(keys, g_aNow, 256);
}

void DesktopInputCursor(int *x, int *y) { DInCursor(x, y); }
void DesktopSetCursor(int x, int y) { DInSetCursor(x, y); }
int DesktopPointerDown(void) { return DInPointerDown(); }
int DesktopContextClick(void) { return DInTookContext(); }
DWORD DesktopDeviceInfo(void)
{
    return (g_pKbd ? 1 : 0) | (g_pMouse ? 2 : 0) | (g_pJoy ? 4 : 0);
}

int DesktopPadKey(DWORD *key)
{
    if (s_nPadRead >= s_nPadCount)
        return 0;
    *key = s_adwPadKeys[s_nPadRead++];
    return 1;
}
