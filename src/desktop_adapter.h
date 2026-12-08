#ifndef DESKTOP_ADAPTER_H
#define DESKTOP_ADAPTER_H
#include <windows.h>

BOOL DesktopGfxInit(void);
void DesktopGfxPresent(void);
void DesktopGfxInfo(DWORD *fields);
void DesktopInputInit(void);
void DesktopInputUpdate(void);
void DesktopKeyboardState(BYTE *keys);
void DesktopInputCursor(int *x, int *y);
void DesktopSetCursor(int x, int y);
int DesktopPointerDown(void);
int DesktopContextClick(void);
int DesktopPadKey(DWORD *key);
DWORD DesktopDeviceInfo(void);
#endif
