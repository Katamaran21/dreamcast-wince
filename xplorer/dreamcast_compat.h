#pragma once

/* Sega's CE 2.12 SDK removes the desktop menu/message-box declarations.
   The full Microsoft COREDLL/GWES in this project provides these APIs.
   Keep the additions local to the SH-4 build using that reduced SDK. */
#ifndef MB_OK
#define MB_OK              0x00000000L
#define MB_ICONERROR       0x00000010L
#define MB_ICONWARNING     0x00000030L
#define MB_ICONINFORMATION 0x00000040L
WINUSERAPI int WINAPI MessageBoxW(HWND, LPCWSTR, LPCWSTR, UINT);
#endif

#ifndef MF_STRING
#define MF_STRING    0x00000000L
#define MF_SEPARATOR 0x00000800L
#define TPM_LEFTALIGN  0x0000L
#define TPM_BOTTOMALIGN 0x0020L
#define TPM_RETURNCMD  0x0100L

typedef struct tagTPMPARAMS {
    UINT cbSize;
    RECT rcExclude;
} TPMPARAMS, *LPTPMPARAMS;

WINUSERAPI HMENU WINAPI CreatePopupMenu(void);
WINUSERAPI BOOL WINAPI AppendMenuW(HMENU, UINT, UINT, LPCWSTR);
WINUSERAPI BOOL WINAPI DestroyMenu(HMENU);
WINUSERAPI BOOL WINAPI TrackPopupMenuEx(HMENU, UINT, int, int, HWND, LPTPMPARAMS);

/* CE exports TrackPopupMenuEx; TrackPopupMenu is an SDK convenience macro. */
#define TrackPopupMenu(menu, flags, x, y, reserved, window, rect) \
    TrackPopupMenuEx((menu), (flags), (x), (y), (window), NULL)
#endif
